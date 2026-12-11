#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Fab 免费 Quixel Megascans 批量下载器（Python 标准库，零第三方依赖）

- 自动创建文件夹：~/Downloads/Quixel_Megascans
- 无需登录：Fab 当前公开接口可直接获取免费 Quixel 素材的下载链接
- 支持断点续传、失败重试、并发下载、按类型/画质筛选、磁盘空间检查

用法：
    python fab_megascans_downloader.py                 # 交互式确认后下载全部
    python fab_megascans_downloader.py --limit 10 --dry-run
    python fab_megascans_downloader.py --types material decal --quality 2k
    python fab_megascans_downloader.py --format fbx --workers 4 --yes

注意：完整库约 2 万+ 素材、体积可达数 TB。请自行确认磁盘空间与网络流量。
"""

import argparse
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BASE = "https://www.fab.com"
SEARCH_URL = BASE + "/i/listings/search"
FORMATS_URL = BASE + "/i/listings/{uid}/asset-formats"
DLINFO_URL = BASE + "/i/listings/{uid}/asset-formats/{fmt}/files/{fid}/download-info"
QUIXEL_UID = "45ea3429-f62c-4f17-aa15-5bb9dfcd0079"
ALL_TYPES = ["3d-model", "material", "decal", "brush"]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125 Safari/537.36"
CHUNK = 1024 * 1024

# 全局请求限速，避免触发 Fab 风控
_rate_lock = threading.Lock()
_last_request = [0.0]
_min_interval = 0.25

_log_lock = threading.Lock()
_state_lock = threading.Lock()
_cancel_event = None
_log_callback = None


class CancelledError(Exception):
    """用户取消下载。"""


def set_rate(seconds: float) -> None:
    global _min_interval
    _min_interval = max(0.0, seconds)


def set_cancel_event(event) -> None:
    global _cancel_event
    _cancel_event = event


def set_log_callback(cb) -> None:
    global _log_callback
    _log_callback = cb


def cancelled() -> bool:
    return _cancel_event is not None and _cancel_event.is_set()


def throttle() -> None:
    if cancelled():
        raise CancelledError()
    with _rate_lock:
        now = time.monotonic()
        wait = _min_interval - (now - _last_request[0])
        if wait > 0:
            if cancelled():
                raise CancelledError()
            time.sleep(wait)
        _last_request[0] = time.monotonic()


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    with _log_lock:
        print(line, flush=True)
        if _log_callback:
            try:
                _log_callback(line)
            except Exception:
                pass
        try:
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def http_json(url: str, retries: int = 5, timeout: int = 40):
    last = None
    for attempt in range(1, retries + 1):
        throttle()
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": UA,
                    "Accept": "application/json, text/plain, */*",
                    "Referer": BASE + "/",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except CancelledError:
            raise
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (401, 403, 404):
                raise
            time.sleep(min(2 ** attempt, 20))
        except Exception as e:
            last = e
            time.sleep(min(2 ** attempt, 20))
    raise RuntimeError(f"请求失败 {url}: {last}")


def safe_name(s: str, limit: int = 150) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s)).strip(" .")
    if not s or s in {".", ".."}:
        s = "untitled"
    return s[:limit]


def category_parts(listing: dict) -> list:
    cat = listing.get("category") or {}
    path = cat.get("path") if isinstance(cat, dict) else str(cat)
    if not path:
        path = listing.get("listingType") or "misc"
    return [safe_name(p) for p in str(path).split("/") if p]


def is_quixel(listing: dict) -> bool:
    # Fab 搜索结果里 Quixel 的 isFree 可能为 False（按其内部促销口径），
    # 但 download-info 接口仍可正常获取，因此只按卖家 UID 过滤。
    user = listing.get("user") or {}
    uid = user.get("uid") if isinstance(user, dict) else None
    return not uid or uid == QUIXEL_UID


def enumerate_type(lt: str, limit: int = 0):
    """枚举单个 listing type 下的 Quixel 素材；limit 为 0 表示全部。"""
    out = []
    seen_cursor = set()
    cursor = None
    while True:
        params = {"seller": "Quixel Megascans"}
        if lt:
            params["listing_types"] = lt
        if cursor:
            params["cursor"] = cursor
        url = SEARCH_URL + "?" + urllib.parse.urlencode(params)
        data = http_json(url)
        for item in data.get("results") or []:
            uid = item.get("uid")
            if not uid or not is_quixel(item):
                continue
            out.append(item)
            if limit and len(out) >= limit:
                return out
        cursor = (data.get("cursors") or {}).get("next")
        if not cursor or cursor in seen_cursor:
            break
        seen_cursor.add(cursor)
    return out


def iter_listings(types, limit: int = 0):
    """并行枚举各类型；yield 顺序不保证，但每个 uid 唯一。"""
    types = list(dict.fromkeys(t for t in types if t))
    if not types:
        types = [None]
    if len(types) == 1:
        yield from enumerate_type(types[0], limit)
        return
    with ThreadPoolExecutor(max_workers=len(types)) as pool:
        futures = [pool.submit(enumerate_type, t, limit) for t in types]
        yielded = 0
        seen_uid = set()
        for fut in as_completed(futures):
            for item in fut.result():
                uid = item.get("uid")
                if uid in seen_uid:
                    continue
                seen_uid.add(uid)
                yield item
                yielded += 1
                if limit and yielded >= limit:
                    return


def format_priority(listing_type: str, forced: str = None):
    if forced:
        return [forced]
    table = {
        "3d-model": ["fbx", "gltf", "converted-files", "additional-files"],
        "material": ["texture-set", "gltf", "additional-files"],
        "decal": ["texture-set", "gltf", "additional-files"],
        "brush": ["image", "additional-files"],
    }
    return table.get(listing_type, ["texture-set", "fbx", "gltf", "image", "additional-files"])


def pick_file(files, quality: str):
    if not files:
        return None
    q = (quality or "raw").lower()
    keys = {
        "raw": ["_raw", "raw"],
        "4k": ["4k"],
        "2k": ["2k"],
        "1k": ["1k"],
        "high": ["high"],
        "mid": ["mid"],
        "low": ["low"],
    }.get(q, [q])
    candidates = list(files)
    for key in keys:
        for f in candidates:
            name = str(f.get("name") or "").lower()
            if key in name:
                return f
    # raw 模式下优先最大文件（通常是完整包），否则取第一个可用文件
    if q == "raw":
        return max(candidates, key=lambda f: f.get("fileSize") or 0)
    return candidates[0]


def get_download_url(uid: str, fmt: str, fid: str) -> str:
    """每次调用都向 Fab 申请新的签名链接（有效期约 5 分钟）。"""
    info = http_json(DLINFO_URL.format(uid=uid, fmt=fmt, fid=fid))
    url = (info.get("downloadInfo") or [{}])[0].get("downloadUrl")
    if not url:
        raise RuntimeError("未返回下载链接")
    return url


def stream_download(url_provider, part: Path, expect_size: int = 0, retries: int = 4) -> None:
    """url_provider 每次重试都会重新申请签名链接，避免过期 410 导致连续失败。"""
    last = None
    for attempt in range(1, retries + 1):
        existing = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": UA, "Referer": BASE + "/"}
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"
        url = url_provider()
        throttle()
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=90) as resp:
                status = getattr(resp, "status", 200)
                mode = "ab" if status == 206 else "wb"
                if mode == "wb":
                    existing = 0
                with part.open(mode) as out:
                    while True:
                        if cancelled():
                            raise CancelledError()
                        chunk = resp.read(CHUNK)
                        if not chunk:
                            break
                        out.write(chunk)
            total = part.stat().st_size
            if expect_size and total != expect_size:
                raise RuntimeError(f"文件大小不符: {total} != {expect_size}")
            return
        except CancelledError:
            raise
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (410, 403):
                # 签名链接过期/失效：立即换新链接重试，保留已下载分片
                log("下载链接已过期，自动换新链接续传")
                continue
            if e.code == 416:  # Range 无效，重新开始
                if part.exists():
                    part.unlink()
                continue
            time.sleep(min(2 ** attempt, 20))
        except Exception as e:
            last = e
            time.sleep(min(2 ** attempt, 20))
    raise RuntimeError(f"下载失败: {last}")


def build_dest(out: Path, listing: dict, file_name: str) -> Path:
    rel = Path(*category_parts(listing)) / safe_name(listing.get("title") or "untitled")
    folder = out / rel
    folder.mkdir(parents=True, exist_ok=True)
    return folder / safe_name(file_name)


def download_asset(listing: dict, out: Path, args, state: dict) -> str:
    uid = listing["uid"]
    title = listing.get("title") or uid
    if cancelled():
        raise CancelledError()
    done = state.setdefault("done", {})
    index = state.get("_index", {})
    if uid in done:
        rel = done[uid]
        p = out / rel
        if p.exists() and p.stat().st_size > 0:
            return "skip-state"
        moved = next((r for r, _ in index.get("by_name", {}).get(Path(rel).name, [])), None)
        if moved:
            done[uid] = moved
            return "skip-moved"
        done.pop(uid, None)

    try:
        formats = http_json(FORMATS_URL.format(uid=uid))
    except CancelledError:
        raise
    except urllib.error.HTTPError as e:
        return f"error: 获取格式失败 HTTP {e.code}"
    except Exception as e:
        return f"error: 获取格式失败 {e}"

    fmt_map = {}
    for f in formats or []:
        code = (f.get("assetFormatType") or {}).get("code")
        if code and f.get("files"):
            fmt_map[code] = f

    chosen_code, chosen_file = None, None
    for code in format_priority(listing.get("listingType"), args.format):
        if code in fmt_map:
            chosen_code = code
            chosen_file = pick_file(fmt_map[code].get("files"), args.quality)
            if chosen_file:
                break
    if not chosen_file:
        return "error: 无可用格式/文件"

    fname = chosen_file.get("name") or f"{uid}.zip"
    expect = chosen_file.get("fileSize") or 0
    dest = build_dest(out, listing, fname)

    def size_ok(p: Path) -> bool:
        if not p.exists():
            return False
        size = p.stat().st_size
        return size > 0 and (not expect or size == expect)

    if size_ok(dest):
        with _state_lock:
            done[uid] = str(dest.relative_to(out))
        return "skip-exists"

    # 目录检索：文件可能被移动到别的子目录，按文件名+大小识别
    found = next(
        (r for r, size in index.get("by_name", {}).get(fname, []) if size > 0 and (not expect or size == expect)),
        None,
    )
    if found:
        with _state_lock:
            done[uid] = found
        log(f"已存在，跳过: {fname}")
        return "skip-found"

    def fresh_url():
        try:
            return get_download_url(uid, chosen_code, chosen_file["uid"])
        except CancelledError:
            raise
        except Exception as e:
            raise RuntimeError(f"获取下载链接失败: {e}") from e

    part = dest.with_suffix(dest.suffix + ".part")
    if not part.exists():
        for rel, _ in index.get("parts", {}).get(fname, []):
            src = out / rel
            if src.exists():
                shutil.move(str(src), str(part))
                log(f"发现未完成分片，继续下载: {fname}")
                break
    try:
        stream_download(fresh_url, part, expect, args.retries)
        os.replace(part, dest)
    except CancelledError:
        raise
    except Exception as e:
        return f"error: {e}"

    with _state_lock:
        state.setdefault("done", {})[uid] = str(dest.relative_to(out))
    log(f"OK  {title} [{chosen_code}] -> {dest.relative_to(out)}")
    return "ok"


def scan_output(out: Path) -> dict:
    """扫描下载目录，建立「文件名 -> (相对路径, 大小)」索引。"""
    index = {"by_name": {}, "parts": {}}
    ignore = {".download_state.json", ".download_state.json.tmp", "download.log"}
    if not out.exists():
        return index
    for p in out.rglob("*"):
        if not p.is_file() or p.name in ignore:
            continue
        try:
            size = p.stat().st_size
        except OSError:
            continue
        rel = str(p.relative_to(out))
        if p.suffix == ".part":
            index["parts"].setdefault(p.name[:-5], []).append((rel, size))
        else:
            index["by_name"].setdefault(p.name, []).append((rel, size))
    return index


def refresh_scan(out: Path, state: dict):
    """重扫目录：校正失效记录，返回 (已有文件数, 分片数, 移除的失效记录数)。"""
    index = scan_output(out)
    state["_index"] = index
    stale = []
    for uid, rel in list(state.get("done", {}).items()):
        p = out / rel
        if p.exists() and p.stat().st_size > 0:
            continue
        name = Path(rel).name
        found = next((r for r, _ in index["by_name"].get(name, [])), None)
        if found:
            state["done"][uid] = found
            continue
        stale.append(uid)
    for uid in stale:
        state["done"].pop(uid, None)
    file_count = sum(len(v) for v in index["by_name"].values())
    part_count = sum(len(v) for v in index["parts"].values())
    return file_count, part_count, len(stale)


def save_state(out: Path, state: dict) -> None:
    tmp = out / ".download_state.json.tmp"
    data = {k: v for k, v in state.items() if not k.startswith("_")}
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, out / ".download_state.json")


def load_state(out: Path) -> dict:
    state_file = out / ".download_state.json"
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {"done": {}}
    state.setdefault("done", {})
    state["_index"] = scan_output(out)
    return state


def run_job(cfg, out: Path, state: dict, progress_cb=None, listings_override=None):
    """供 CLI 与 GUI 共用的执行入口。返回 (stats, listings)。"""
    global LOG_FILE
    out.mkdir(parents=True, exist_ok=True)
    LOG_FILE = out / "download.log"
    set_rate(cfg.delay)

    log("=" * 60)
    log(f"输出目录: {out}")
    log(f"类型: {cfg.types} | 画质: {cfg.quality} | 格式: {getattr(cfg, 'format', None) or '自动'} | 并发: {cfg.workers}")
    log("警告: 完整库约 2 万+ 素材，体积可达数 TB；请确认磁盘空间和网络流量。")

    files, parts, stale = refresh_scan(out, state)
    log(f"目录检测: 已有文件 {files} 个 | 未完成分片 {parts} 个 | 清理失效记录 {stale} 条")
    save_state(out, state)

    free_gb = shutil.disk_usage(out).free / (1024 ** 3)
    if free_gb < getattr(cfg, "min_free_gb", 20):
        log(f"磁盘剩余空间仅 {free_gb:.1f} GB，低于阈值 {cfg.min_free_gb} GB，退出。")
        return {"error": 1, "ok": 0, "skip-state": 0, "skip-exists": 0, "skip-found": 0, "skip-moved": 0}, []

    if listings_override is not None:
        listings = list(listings_override)
    else:
        log("正在枚举 Fab 上的 Quixel 素材列表...")
        listings = list(iter_listings(cfg.types, cfg.limit))
    log(f"共找到 {len(listings)} 个素材（已完成 {len(state['done'])} 个）。")

    if getattr(cfg, "dry_run", False):
        for i, item in enumerate(listings[:30], 1):
            log(f"  {i:>3}. [{item.get('listingType')}] {item.get('title')} ({item['uid']})")
        if len(listings) > 30:
            log(f"  ... 其余 {len(listings) - 30} 个省略")
        return {"ok": 0, "skip-state": 0, "skip-exists": 0, "skip-found": 0, "skip-moved": 0, "error": 0}, listings

    if not getattr(cfg, "yes", False):
        print(f"\n即将下载 {len(listings)} 个素材到: {out}")
        ans = input("确认请输入 YES（区分大小写）: ").strip()
        if ans != "YES":
            log("已取消。")
            return {"cancel": 1, "ok": 0, "skip-state": 0, "skip-exists": 0, "skip-found": 0, "skip-moved": 0, "error": 0}, listings

    stats = {"ok": 0, "skip-state": 0, "skip-exists": 0, "skip-found": 0, "skip-moved": 0, "error": 0}
    try:
        with ThreadPoolExecutor(max_workers=max(1, cfg.workers)) as pool:
            futures = {pool.submit(download_asset, item, out, cfg, state): item for item in listings}
            for n, fut in enumerate(as_completed(futures), 1):
                item = futures[fut]
                try:
                    result = fut.result()
                except CancelledError:
                    for f in futures:
                        f.cancel()
                    raise
                except Exception as e:
                    result = f"error: {e}"
                key = "error" if result.startswith("error") else result
                stats[key] = stats.get(key, 0) + 1
                if key == "error":
                    log(f"FAIL {item.get('title')}: {result}")
                if progress_cb:
                    try:
                        progress_cb(n, len(listings), dict(stats))
                    except Exception:
                        pass
                if n % 20 == 0:
                    log(f"进度 {n}/{len(listings)} | 成功 {stats['ok']} 跳过 {sum(stats.get(k, 0) for k in ('skip-state', 'skip-exists', 'skip-found', 'skip-moved'))} 失败 {stats['error']}")
                    save_state(out, state)
    except CancelledError:
        log("已取消，保存进度后退出。")
        stats["cancel"] = 1
    except KeyboardInterrupt:
        log("收到中断，保存进度后退出。")
        stats["cancel"] = 1
    finally:
        save_state(out, state)

    log(f"完成: 成功 {stats['ok']} | 跳过 {sum(stats.get(k, 0) for k in ('skip-state', 'skip-exists', 'skip-found', 'skip-moved'))} | 失败 {stats['error']}")
    log(f"素材目录: {out}")
    return stats, listings


def main() -> int:
    ap = argparse.ArgumentParser(description="Fab 免费 Quixel Megascans 批量下载器")
    ap.add_argument("--folder", help="输出目录，默认 ~/Downloads/Quixel_Megascans")
    ap.add_argument("--types", nargs="*", default=ALL_TYPES, help="素材类型，默认全部四类")
    ap.add_argument("--limit", type=int, default=0, help="最多下载多少个素材（0=不限）")
    ap.add_argument("--quality", default="raw", choices=["raw", "4k", "2k", "1k", "high", "mid", "low"])
    ap.add_argument("--format", help="强制指定格式代码，如 fbx / texture-set / gltf")
    ap.add_argument("--workers", type=int, default=4, help="并发数，默认 4")
    ap.add_argument("--delay", type=float, default=0.25, help="API 请求最小间隔秒数")
    ap.add_argument("--retries", type=int, default=4, help="单文件重试次数")
    ap.add_argument("--min-free-gb", type=float, default=20, help="剩余空间低于该值时停止")
    ap.add_argument("--dry-run", action="store_true", help="只列出计划，不下载")
    ap.add_argument("--yes", action="store_true", help="跳过交互确认")
    args = ap.parse_args()

    out = Path(args.folder).expanduser() if args.folder else Path.home() / "Downloads" / "Quixel_Megascans"
    state = load_state(out)
    run_job(args, out, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
