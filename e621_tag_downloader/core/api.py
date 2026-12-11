"""e621 API 客户端：分页抓取标签 / 帖子，内置线程安全限速。"""
import threading
import time

import requests

from .models import Post, Tag

BASE_URL = "https://e621.net"

RETRYABLE = (
    requests.exceptions.ProxyError,
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    requests.exceptions.SSLError,
)


def apply_proxy(session: requests.Session, cfg: dict) -> None:
    """空=系统代理；none=禁用；否则使用给定代理地址。"""
    proxy = str(cfg.get("proxy") or "").strip()
    if proxy == "none":
        session.trust_env = False
        session.proxies = {}
    elif proxy:
        session.proxies = {"http": proxy, "https": proxy}


class RateLimiter:
    """最小间隔限速器，供多线程共享。"""

    def __init__(self, delay: float):
        self.delay = max(0.0, float(delay))
        self._last = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            remain = self.delay - (now - self._last)
            if remain > 0:
                time.sleep(remain)
            self._last = time.monotonic()


class E621Client:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": cfg.get("user_agent", "E621TagDownloader/1.0"),
            "Accept": "application/json",
        })
        apply_proxy(self.session, cfg)
        self.limiter = RateLimiter(cfg.get("request_delay", 1.0))
        self._stop = threading.Event()

    def cancel(self) -> None:
        self._stop.set()

    @property
    def cancelled(self) -> bool:
        return self._stop.is_set()

    def _get(self, path: str, params: dict):
        attempts = max(1, min(10, int(self.cfg.get("retry_count", 4))))
        backoff = max(0.0, float(self.cfg.get("retry_backoff", 1.0)))
        last_error = ""
        for attempt in range(1, attempts + 1):
            if self.cancelled:
                raise InterruptedError("cancelled")
            self.limiter.wait()
            try:
                resp = self.session.get(BASE_URL + path, params=params, timeout=40)
            except RETRYABLE as exc:
                last_error = f"网络错误：{exc}"
                if attempt < attempts:
                    time.sleep(backoff * (2 ** (attempt - 1)))
                    continue
                break
            try:
                data = resp.json()
            except Exception:
                data = None
            if resp.status_code >= 500 and attempt < attempts:
                last_error = f"HTTP {resp.status_code}"
                time.sleep(backoff * (2 ** (attempt - 1)))
                continue
            if not resp.ok:
                message = ""
                if isinstance(data, dict):
                    message = data.get("message") or data.get("error") or ""
                if not message:
                    message = resp.text[:200]
                raise RuntimeError(f"HTTP {resp.status_code}: {message}")
            return data
        raise RuntimeError(f"{last_error}（已重试 {attempts} 次）")

    def fetch_tags(self, progress=None, batch_cb=None) -> list[Tag]:
        """按数量降序分页抓取标签，每页回调一次以便增量刷新。"""
        tags: list[Tag] = []
        max_tags = int(self.cfg.get("max_tags", 20000))
        # e621 目前标签接口 limit 上限为 320，超过会返回 410 Gone。
        page_size = min(320, max(1, int(self.cfg.get("tag_page_size", 320))))
        page = 1
        while len(tags) < max_tags and not self.cancelled:
            data = self._get("/tags.json", {
                "search[order]": "count",
                "limit": page_size,
                "page": page,
            })
            if not data:
                break
            batch = []
            for item in data:
                # 新版接口返回 post_count，旧版为 count
                count = item.get("post_count", item.get("count", 0))
                tag = Tag(
                    name=item.get("name", ""),
                    count=int(count or 0),
                    category=int(item.get("category", 0) or 0),
                )
                tags.append(tag)
                batch.append(tag)
            if len(tags) > max_tags:
                batch = batch[:max_tags - (len(tags) - len(batch))]
                tags = tags[:max_tags]
            if batch_cb and batch:
                batch_cb(batch)
            if progress:
                progress(len(tags), max_tags)
            if len(data) < page_size or len(tags) >= max_tags:
                break
            interval = max(0.0, float(self.cfg.get("tag_refresh_interval", 2.0)))
            if interval > 0:
                time.sleep(interval)
            page += 1
        return tags[:max_tags]

    def fetch_posts_page(self, tag_string: str, page: int = 1) -> list[Post]:
        limit = min(320, max(1, int(self.cfg.get("post_page_size", 320))))
        data = self._get("/posts.json", {
            "tags": tag_string,
            "page": page,
            "limit": limit,
        })
        # 新版接口顶层直接是数组，旧版为 {"posts": [...]}
        items = data if isinstance(data, list) else (data.get("posts", []) if isinstance(data, dict) else [])
        result = []
        for item in items:
            files = item.get("files") or {}
            original = files.get("original") or {}
            url = original.get("url", "")
            if not url:
                legacy = item.get("file") or {}
                url = legacy.get("url", "") or item.get("file_url", "")
            if not url:
                continue
            preview_files = files.get("preview") or {}
            preview_url = (
                preview_files.get("jpg")
                or preview_files.get("webp")
                or (item.get("preview") or {}).get("url", "")
            )
            tags = item.get("tags") or ""
            if isinstance(tags, list):
                tags = " ".join(str(t) for t in tags)
            result.append(Post(
                id=int(item["id"]),
                file_url=url,
                preview_url=preview_url,
                tags=str(tags),
                rating=str(item.get("rating") or ""),
            ))
        return result

    def fetch_all_posts(self, tag_string: str, progress=None) -> list[Post]:
        posts: list[Post] = []
        page = 1
        while not self.cancelled:
            batch = self.fetch_posts_page(tag_string, page=page)
            if not batch:
                break
            posts.extend(batch)
            if progress:
                progress(len(posts))
            limit = min(320, max(1, int(self.cfg.get("post_page_size", 320))))
            if len(batch) < limit:
                break
            page += 1
        return posts

    def fetch_post_by_id(self, post_id) -> Post | None:
        batch = self.fetch_posts_page(f"id:{post_id}", page=1)
        return batch[0] if batch else None
