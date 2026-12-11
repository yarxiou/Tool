"""并发下载管理器：可配置频率 / 并发数，支持跳过已存在文件与取消。"""
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse

import requests

from .api import RETRYABLE, RateLimiter, apply_proxy
from .models import Post

INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _extension_of(url: str) -> str:
    name = os.path.basename(urlparse(url).path)
    ext = os.path.splitext(name)[1].lstrip(".").lower()
    return ext or "jpg"


def render_filename(post: Post, index: int, template: str, tag_string: str = "") -> str:
    """按模板生成文件名。支持 {tags} {index} {id} {ext} {rating}。"""
    ext = _extension_of(post.file_url)
    tags = INVALID_CHARS.sub("_", tag_string or "").strip()
    tags = re.sub(r"\s+", "_", tags).strip("_")
    if len(tags) > 120:
        tags = tags[:120]
    values = {
        "tags": tags,
        "index": index,
        "id": post.id,
        "ext": ext,
        "rating": post.rating,
    }
    try:
        name = template.format(**values)
    except Exception:
        name = f"{tags}_{index}.{ext}"
    name = INVALID_CHARS.sub("_", str(name)).strip(" .")
    if not name:
        name = f"{post.id}_{index}.{ext}"
    return name


class DownloadManager:
    def __init__(self, cfg: dict, progress=None, record=None):
        self.cfg = cfg
        self.progress = progress
        self.record = record
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.rate = RateLimiter(cfg.get("download_delay", 0.3))

    def cancel(self) -> None:
        self._stop.set()

    @property
    def cancelled(self) -> bool:
        return self._stop.is_set()

    def run(self, posts: list[Post], directory: str, tag_string: str = "") -> dict:
        target = Path(directory)
        target.mkdir(parents=True, exist_ok=True)
        stats = {"ok": 0, "fail": 0, "skip": 0}
        total = len(posts)
        workers = max(1, min(16, int(self.cfg.get("max_concurrent", 3))))
        template = self.cfg.get("naming_template") or "{tags}_{index}.{ext}"

        session = requests.Session()
        session.headers.update({
            "User-Agent": self.cfg.get("user_agent", "E621TagDownloader/1.0")
        })
        apply_proxy(session, self.cfg)
        attempts = max(1, min(10, int(self.cfg.get("retry_count", 4))))
        backoff = max(0.0, float(self.cfg.get("retry_backoff", 1.0)))

        def one(post: Post, index: int) -> str:
            if self.cancelled:
                return "skip"
            path = target / render_filename(post, index, template, tag_string)
            if path.exists() and path.stat().st_size > 0:
                return "skip"
            for attempt in range(1, attempts + 1):
                if self.cancelled:
                    return "skip"
                self.rate.wait()
                try:
                    resp = session.get(post.file_url, timeout=120)
                    if resp.status_code >= 500 and attempt < attempts:
                        time.sleep(backoff * (2 ** (attempt - 1)))
                        continue
                    resp.raise_for_status()
                except RETRYABLE:
                    if attempt < attempts:
                        time.sleep(backoff * (2 ** (attempt - 1)))
                        continue
                    return "fail"
                except requests.exceptions.RequestException:
                    return "fail"
                tmp = path.with_name(path.name + ".part")
                tmp.write_bytes(resp.content)
                tmp.replace(path)
                if self.record:
                    self.record(post, str(path))
                return "ok"
            return "fail"

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(one, p, i): p for i, p in enumerate(posts, 1)
            }
            done = 0
            for future in as_completed(futures):
                done += 1
                try:
                    key = future.result()
                except Exception:
                    key = "fail"
                with self._lock:
                    stats[key] += 1
                if self.progress:
                    self.progress(done, total, dict(stats))
                if self.cancelled:
                    for f in futures:
                        f.cancel()
                    break
        return stats
