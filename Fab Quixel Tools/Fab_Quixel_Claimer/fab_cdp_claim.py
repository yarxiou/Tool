#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fab Quixel 一键入库（借用户自己的浏览器登录态）。

流程：
  1) 用独立用户目录启动“正常 Edge”（非 Playwright 自动化）。浏览器进程脱离本程序，
     关闭本程序不会关闭浏览器；用户可在窗口中慢慢登录。
  2) 用户手动登录 Epic/Fab。
  3) 读取登录态有三条路：
       a. CDP 从已打开窗口读取（推荐）
       b. 直接从专用 profile 的 Cookie 数据库解密（浏览器关着也能读）
       c. 手动粘贴 Cookie 字符串（兜底）
  4) 用标准库 HTTP 调用 Fab 官方批量领取接口。
"""

import base64
import json
import os
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

try:
    import ctypes
except ImportError:  # pragma: no cover
    ctypes = None

BASE = "https://www.fab.com"
ME_URL = BASE + "/i/users/me"
CSRF_URL = BASE + "/i/csrf"
CLAIM_URL = BASE + "/i/entitlements/quixel/claim-assets"
LIBRARY_URL = BASE + "/library"
LOGIN_URL = BASE + "/"

PORT = 9333
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

_emit = print
_cancel = threading.Event()


def set_log_callback(cb):
    global _emit
    _emit = cb or print


def set_cancel_event(event):
    global _cancel
    _cancel = event or threading.Event()


def log(msg: str) -> None:
    _emit(msg)


def base_dir() -> Path:
    root = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    d = Path(root) / "FabQuixelClaimer"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cookie_file() -> Path:
    return base_dir() / "cookies.json"


def profile_dir() -> Path:
    d = base_dir() / "edge_profile"
    d.mkdir(parents=True, exist_ok=True)
    return d


def clear_session() -> None:
    p = cookie_file()
    if p.exists():
        p.unlink()


def edge_path() -> str:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    raise RuntimeError("未找到 Edge 或 Chrome 浏览器")


def _cdp_alive() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def launch_login_browser() -> None:
    """启动独立浏览器窗口并打开 Fab。

    不再带 --remote-debugging-port：调试端口是 Cloudflare/站点识别自动化的主要特征，
    会导致手动登录反复失败。改用“正常浏览器登录 → 关闭浏览器 → 读 Cookie 数据库”。
    用 DETACHED_PROCESS + CREATE_NEW_PROCESS_GROUP 让浏览器脱离本程序进程组，
    因此关闭本程序不会连带关闭浏览器。
    """
    if _cdp_alive():
        log("检测到旧版调试浏览器仍在运行；建议关闭它后重新打开登录窗口。")
    exe = edge_path()
    args = [
        exe,
        f"--user-data-dir={profile_dir()}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",
        LOGIN_URL,
    ]
    kwargs = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.name == "nt":
        detached = getattr(subprocess, "DETACHED_PROCESS", 0x8)
        new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
        breakaway = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB
        try:
            subprocess.Popen(args, creationflags=detached | new_group | breakaway, **kwargs)
        except Exception:
            # 父进程不在 Job 中时 breakaway 会失败，回退到普通脱离
            subprocess.Popen(args, creationflags=detached | new_group, **kwargs)
    else:
        subprocess.Popen(args, **kwargs)
    log("已打开独立浏览器窗口（关闭本程序不会影响它）。请在窗口中登录 Fab/Epic；"
        "登录完成后关闭该浏览器窗口，再回到本程序点“读取登录态”。")


# ---------- Cookie 读取 ----------
def _save_cookies(cookies) -> dict:
    data = {"cookies": cookies}
    cookie_file().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"已读取登录态（{len(cookies)} 个 fab.com Cookie）。")
    return {"ok": True, "count": len(cookies), "source": "saved"}


def _dpapi_key_from_local_state(ls_path: Path):
    """从 Edge/Chrome Local State 解出 AES-GCM 密钥。"""
    if not ls_path.exists():
        return None
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
    except Exception:
        return None
    try:
        ls = json.loads(ls_path.read_text(encoding="utf-8", errors="ignore"))
        enc = base64.b64decode(ls["os_crypt"]["encrypted_key"])
        if enc[:5] != b"DPAPI":
            return None
        if ctypes is None or os.name != "nt":
            return None

        class BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

        inp = BLOB(len(enc) - 5, ctypes.cast(ctypes.create_string_buffer(enc[5:]), ctypes.POINTER(ctypes.c_byte)))
        out = BLOB()
        if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
            return None
        return ctypes.string_at(out.pbData, out.cbData)
    except Exception:
        return None


def _read_locked_sqlite(src: Path) -> bytes:
    """读取可能被浏览器独占的 SQLite 文件（Windows FILE_SHARE_READ/WRITE/DELETE）。"""
    try:
        return src.read_bytes()
    except Exception:
        pass
    if ctypes is None or os.name != "nt":
        raise RuntimeError("无法读取浏览器 Cookie 数据库")
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                           ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    GENERIC_READ = 0x80000000
    SHARE = 0x1 | 0x2 | 0x4
    OPEN_EXISTING = 3
    h = k.CreateFileW(str(src), GENERIC_READ, SHARE, None, OPEN_EXISTING, 0x80000000, None)
    if h is None or h == -1 or h == 0xFFFFFFFFFFFFFFFF:
        raise RuntimeError("浏览器正在使用 Cookie 数据库，请关闭浏览器后重试，或使用 CDP 读取")
    try:
        buf = ctypes.create_string_buffer(4 * 1024 * 1024)
        n = wintypes.DWORD()
        chunks = []
        while k.ReadFile(h, buf, len(buf), ctypes.byref(n), None) and n.value:
            chunks.append(buf.raw[:n.value])
        return b"".join(chunks)
    finally:
        k.CloseHandle(h)


def read_profile_cookies() -> dict:
    """直接从专用 profile 的 Cookie 数据库解密读取（不依赖浏览器是否打开）。"""
    base = profile_dir()
    ls_path = base / "Local State"
    ck_path = base / "Default" / "Network" / "Cookies"
    if not ck_path.exists():
        return {"ok": False, "error": "尚未创建浏览器配置，请先点“打开登录窗口”"}
    key = _dpapi_key_from_local_state(ls_path)
    if not key:
        return {"ok": False, "error": "无法获取浏览器解密密钥（缺少 cryptography 组件）"}

    tmp = base_dir() / "_cookies_copy.db"
    try:
        tmp.write_bytes(_read_locked_sqlite(ck_path))
        conn = sqlite3.connect(tmp)
        rows = conn.execute(
            "select host_key,name,encrypted_value,path from cookies where host_key like '%fab.com%'"
        ).fetchall()
        conn.close()
    except Exception as e:
        return {"ok": False, "error": f"读取 Cookie 数据库失败: {e}"}
    finally:
        try:
            tmp.unlink()
        except Exception:
            pass

    cookies = []
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        aes = AESGCM(key)
        for host, name, enc, path in rows:
            try:
                if enc[:3] in (b"v10", b"v11") and len(enc) >= 28:
                    plain = aes.decrypt(enc[3:15], enc[15:], None)
                    # Edge 138+ 采用 app-bound 格式：明文前 32 字节是固定二进制头，
                    # 真正的 Cookie 值从偏移 32 开始。若前缀含非可打印字符则剥离。
                    if len(plain) > 32 and any(b < 32 or b > 126 for b in plain[:32]):
                        plain = plain[32:]
                elif enc.startswith(b"DPAPI"):
                    continue
                else:
                    plain = enc
                cookies.append({
                    "name": name,
                    "value": plain.decode("utf-8", "ignore"),
                    "domain": host,
                    "path": path or "/",
                })
            except Exception:
                continue
    except Exception as e:
        return {"ok": False, "error": f"解密 Cookie 失败: {e}"}

    if not any(c["name"] == "fab_sessionid" for c in cookies):
        return {"ok": False, "error": "配置中未发现 fab_sessionid，请先在浏览器中登录 Fab/Epic"}
    return _save_cookies(cookies)


def parse_manual_cookie(text: str) -> dict:
    """解析用户粘贴的 Cookie 字符串（浏览器 F12 → Network → Cookie 请求头）。"""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "Cookie 字符串为空"}
    if text.lstrip().startswith("{"):
        try:
            obj = json.loads(text)
            items = obj.get("cookies") if isinstance(obj, dict) else obj
            cookies = []
            for it in items or []:
                cookies.append({
                    "name": it.get("name"),
                    "value": it.get("value", ""),
                    "domain": it.get("domain", ".fab.com"),
                    "path": it.get("path", "/"),
                })
            if not any(c["name"] == "fab_sessionid" for c in cookies):
                return {"ok": False, "error": "JSON 中未发现 fab_sessionid"}
            return _save_cookies(cookies)
        except Exception as e:
            return {"ok": False, "error": f"解析 JSON 失败: {e}"}
    cookies = []
    for part in text.split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        cookies.append({"name": name.strip(), "value": value.strip(), "domain": ".fab.com", "path": "/"})
    if not any(c["name"] == "fab_sessionid" for c in cookies):
        return {"ok": False, "error": "字符串中未发现 fab_sessionid，请确认复制了 Fab 站点的 Cookie"}
    return _save_cookies(cookies)


# ---------- CDP ----------
def _cdp_json(path: str):
    url = f"http://127.0.0.1:{PORT}{path}"
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def _ws_connect(ws_url: str):
    from websocket import create_connection
    return create_connection(ws_url, timeout=10, suppress_origin=True)


def _ws_call(ws, mid: int, method: str, params=None):
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(ws.recv())
        if msg.get("id") == mid:
            if "error" in msg:
                raise RuntimeError(str(msg["error"]))
            return msg.get("result", {})


def read_browser_cookies(timeout_s: int = 60, interval_s: float = 2.0) -> dict:
    """等待登录完成并读取 Cookie。

    新模式下浏览器不带调试端口，所以直接轮询 profile 的 Cookie 数据库：
    用户在浏览器里登录成功后关闭窗口，数据库解锁，本函数即可读到 fab_sessionid。
    interval_s 由用户可调，避免高频检测被站点/风控误判为自动化。
    兼容：若检测到旧版调试浏览器仍在（CDP 可用），也优先走 CDP。
    """
    deadline = time.time() + timeout_s
    last = ""
    ticks = 0
    while time.time() < deadline:
        if _cancel.is_set():
            return {"ok": False, "error": "已取消"}

        # 优先：直接从配置文件读取（浏览器关闭后可读，无自动化特征）
        res = read_profile_cookies()
        if res.get("ok"):
            return res
        last = res.get("error") or ""

        # 兼容旧版调试浏览器
        if _cdp_alive():
            try:
                targets = _cdp_json("/json/list")
                page = next(
                    (t for t in targets if t.get("type") == "page" and "fab.com" in (t.get("url") or "")),
                    None,
                )
                if page:
                    ws = _ws_connect(page["webSocketDebuggerUrl"])
                    try:
                        res2 = _ws_call(ws, 1, "Network.getCookies", {"urls": [BASE + "/"]})
                        cookies = res2.get("cookies") or []
                        if any(c.get("name") == "fab_sessionid" for c in cookies):
                            return _save_cookies([
                                {
                                    "name": c.get("name"),
                                    "value": c.get("value"),
                                    "domain": c.get("domain"),
                                    "path": c.get("path", "/"),
                                }
                                for c in cookies
                                if (c.get("domain") or "").endswith("fab.com")
                            ])
                    finally:
                        ws.close()
            except Exception as e:
                last = str(e)

        ticks += 1
        if ticks % max(1, int(5 / max(0.5, interval_s))) == 0:
            log(f"等待登录中... 每 {interval_s:g} 秒检测一次（已完成 {ticks} 次）")
        # 可中断的休眠，精度 0.2s
        end = time.monotonic() + max(0.5, interval_s)
        while time.monotonic() < end:
            if _cancel.is_set():
                return {"ok": False, "error": "已取消"}
            time.sleep(min(0.2, end - time.monotonic()))

    return {"ok": False, "error": last or "等待超时，请确认已登录并关闭浏览器窗口"}


# ---------- HTTP ----------
def _load_cookies():
    p = cookie_file()
    if not p.exists():
        return []
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d.get("cookies") or []
    except Exception:
        return []


def _cookie_header(cookies) -> str:
    return "; ".join(f"{c['name']}={c['value']}" for c in cookies if c.get("name"))


def _request(url, cookies, method="GET", headers=None, data=None, timeout=30, retries=3):
    h = {
        "User-Agent": _UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Cookie": _cookie_header(cookies),
        "X-Requested-With": "XMLHttpRequest",
    }
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h, data=data, method=method)
    short = url.replace(BASE, "")
    last = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8", "ignore"), r.headers
        except urllib.error.HTTPError as e:
            if e.code >= 500 and attempt < retries:
                last = e
                log(f"[网络重试] {method} {short} HTTP {e.code}，第 {attempt}/{retries} 次，稍后重试")
                time.sleep(min(2 ** attempt, 8))
                continue
            return e.code, e.read().decode("utf-8", "ignore"), e.headers
        except (TimeoutError, ConnectionError, OSError) as e:
            last = e
            if attempt < retries:
                delay = min(2 ** attempt, 8)
                log(f"[网络重试] {method} {short} 超时/连接失败（{e}），{delay}s 后重试 {attempt}/{retries}")
                time.sleep(delay)
                continue
    raise RuntimeError(f"网络请求失败（重试 {retries} 次）: {method} {url}: {last}")


def _user_label(user: dict) -> str:
    if not user:
        return "未知账号"
    for key in ("displayName", "name", "username", "email"):
        if user.get(key):
            return str(user[key])
    return "已登录账号"


def check_session() -> dict:
    cookies = _load_cookies()
    if not cookies:
        return {"ok": False, "user": None, "error": "未读取登录态", "claimed": None}
    status, body, _ = _request(ME_URL, cookies)
    if status != 200:
        return {"ok": False, "user": None, "error": f"HTTP {status}", "claimed": None}
    try:
        user = json.loads(body)
    except Exception as e:
        return {"ok": False, "user": None, "error": f"解析失败: {e}", "claimed": None}
    return {
        "ok": True,
        "user": user,
        "error": "",
        "claimed": bool(user.get("hasClaimedQuixelAssets")) if "hasClaimedQuixelAssets" in user else None,
    }


def _claim_state_path() -> Path:
    return base_dir() / "claim_state.json"


def _load_claim_state() -> dict:
    p = _claim_state_path()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        d.setdefault("done", {})
        return d
    except Exception:
        return {"done": {}}


def _save_claim_state(state: dict) -> None:
    tmp = _claim_state_path().with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, _claim_state_path())


# ---------- 入库清单快照（避免重启后重复全量枚举） ----------

def _queue_path() -> Path:
    return base_dir() / "claim_queue.json"


def _load_queue() -> dict:
    try:
        d = json.loads(_queue_path().read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return {}
        d.setdefault("version", 1)
        d.setdefault("items", [])
        d.setdefault("cursor_uid", "")
        d.setdefault("cursor_index", 0)
        d.setdefault("failed", [])
        d.setdefault("built_at", "")
        d.setdefault("account", "")
        d.setdefault("types", [])
        return d
    except Exception:
        return {}


def _save_queue(q: dict) -> None:
    tmp = _queue_path().with_suffix(".json.qtmp")
    tmp.write_text(json.dumps(q, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, _queue_path())


def queue_info() -> dict:
    """只读快照摘要，供 GUI 启动时展示，确认断点位置。"""
    q = _load_queue()
    items = q.get("items") or []
    return {
        "ok": bool(items),
        "built_at": q.get("built_at") or "",
        "account": q.get("account") or "",
        "user_label": q.get("user_label") or "",
        "types": q.get("types") or [],
        "total": len(items),
        "cursor_uid": q.get("cursor_uid") or "",
        "cursor_index": q.get("cursor_index") or 0,
        "failed": (q.get("failed") or [])[-10:],
    }


def _account_key(user: dict) -> str:
    if not user:
        return ""
    for key in ("id", "uid", "userId", "email", "displayName", "name"):
        if user.get(key):
            return str(user[key])
    return "unknown"


def _valid_queue(q: dict, user: dict, types=None) -> bool:
    if not q or q.get("version") != 1 or not q.get("items"):
        return False
    acct = q.get("account") or ""
    if acct and acct != _account_key(user):
        return False
    if types is not None:
        qt = sorted(q.get("types") or [])
        if qt and qt != sorted(types):
            return False
    return True


def rebuild_queue(types=None, user=None, progress_cb=None) -> dict:
    """全量枚举一次，生成待入库清单快照。仅首次或手动重建时调用。"""
    import fab_megascans_downloader as D
    types = types or D.ALL_TYPES
    cookies = _load_cookies()
    if not cookies:
        return {"ok": False, "error": "未读取登录态", "count": 0}
    if user is None:
        info = check_session()
        if not info.get("ok"):
            return {"ok": False, "error": info.get("error") or "登录态失效", "count": 0}
        user = info.get("user")
    done = set(_load_claim_state()["done"])
    log(f"重建清单: 开始全量枚举（类型 {', '.join(types)}；首次较慢，之后直接读清单）。")
    seen = set()
    items = []
    pages = [0]

    def on_page(tag, n, found, err):
        pages[0] += 1
        if err and not err.startswith("警告:"):
            log(f"[重建清单] 枚举 {tag} 第 {n} 页 {err}")
        elif pages[0] == 1 or pages[0] % 20 == 0:
            log(f"[重建清单] 已读取 {pages[0]} 页，待入库 {len(items)} 个")
            if progress_cb:
                try:
                    progress_cb({"pages": pages[0], "count": len(items)})
                except Exception:
                    pass

    try:
        for lt, item in enum_claimable(types, 0, on_page, done):
            if _cancel.is_set():
                log("[重建清单] 已取消，未写入清单。")
                return {"ok": False, "error": "已取消", "count": len(items)}
            uid = item.get("uid")
            if not uid or uid in seen:
                continue
            seen.add(uid)
            items.append({
                "uid": uid,
                "title": item.get("title") or uid,
                "type": lt,
                "category": (item.get("category") or {}).get("name") or "",
            })
    except Exception as e:
        return {"ok": False, "error": str(e), "count": len(items)}

    now = time.strftime("%Y-%m-%d %H:%M:%S")
    q = {
        "version": 1,
        "account": _account_key(user),
        "user_label": _user_label(user),
        "types": list(types),
        "built_at": now,
        "cursor_uid": "",
        "cursor_index": 0,
        "failed": [],
        "items": items,
    }
    _save_queue(q)
    log(f"重建清单完成: 待入库 {len(items)} 个，时间 {now}。已保存到 {_queue_path().name}。")
    return {"ok": True, "count": len(items), "built_at": now, "queue": q}


def _added_total_in_state(state: dict) -> int:
    """本机记录中真正新增成功（2xx）的入库总数；409/无免费 offer 不计入。"""
    return sum(
        1 for v in (state.get("done") or {}).values()
        if isinstance(v, dict) and isinstance(v.get("status"), int) and 200 <= v["status"] < 300
    )


def _pick_free_offer(detail: dict):
    """从 listing 详情里选一个免费 offer（优先 personal）。"""
    licenses = detail.get("licenses") or []
    free = [x for x in licenses if (x.get("priceTier") or {}).get("price") == 0]
    for slug in ("personal", "uefn-reference-only", "professional"):
        for x in free:
            if x.get("slug") == slug and x.get("offerId"):
                return x["offerId"]
    return free[0].get("offerId") if free and free[0].get("offerId") else None


_PAGE_CAP = 208  # Fab 搜索单查询约 5000 条上限（每页 24）


def _iter_listing_type(lt: str, limit: int = 0, on_page=None, categories=None, label=None):
    """逐页枚举，边取边 yield。

    注意：Fab 搜索对单个查询有约 5000 条（208 页）上限。只按类型枚举会在
    约 5000 条处提前结束，漏掉后面的素材；因此另按 category 细分补查。
    """
    import urllib.parse
    import fab_megascans_downloader as D

    tag = label or categories or lt or "全部"
    seen_cursor = set()
    cursor = None
    pages = 0
    found = 0
    while True:
        params = {"seller": "Quixel Megascans"}
        if lt:
            params["listing_types"] = lt
        if categories:
            params["categories"] = categories
        if cursor:
            params["cursor"] = cursor
        url = D.SEARCH_URL + "?" + urllib.parse.urlencode(params)
        try:
            data = D.http_json(url)
        except Exception as e:
            if on_page:
                on_page(tag, pages + 1, found, f"读取失败: {e}")
            return
        pages += 1
        for item in data.get("results") or []:
            uid = item.get("uid")
            if not uid or not D.is_quixel(item):
                continue
            yield lt, item
            found += 1
            if limit and found >= limit:
                return
        cursor = (data.get("cursors") or {}).get("next")
        if on_page:
            err = "警告: 疑似达到单查询 5000 条上限，请进一步细分" if pages >= _PAGE_CAP else ""
            on_page(tag, pages, found, err)
        if not cursor or cursor in seen_cursor or pages >= _PAGE_CAP:
            return
        seen_cursor.add(cursor)


def enum_claimable(types=None, limit: int = 0, on_page=None, skip_uids=None):
    """枚举全部可领取 Quixel 素材：先按类型，再按分类补查以绕过 5000 条上限。"""
    import fab_megascans_downloader as D
    types = types or D.ALL_TYPES
    skip_uids = skip_uids or set()
    seen = set(skip_uids)
    cats = set()
    count = 0

    for lt in types:
        remaining = (limit - count) if limit else 0
        for _, item in _iter_listing_type(lt, remaining, on_page):
            uid = item.get("uid")
            slug = (item.get("category") or {}).get("slug")
            if slug:
                cats.add(slug)
            if not uid or uid in seen:
                continue
            seen.add(uid)
            yield lt, item
            count += 1
            if limit and count >= limit:
                return

    if cats:
        log(f"基础枚举完成，发现 {len(cats)} 个分类；按分类补查，绕过单查询 5000 条上限。")
    for cat in sorted(cats):
        remaining = (limit - count) if limit else 0
        for _, item in _iter_listing_type(None, remaining, on_page, categories=cat, label=f"分类 {cat}"):
            uid = item.get("uid")
            if not uid or uid in seen:
                continue
            seen.add(uid)
            ltype = item.get("listingType")
            if ltype and ltype not in types:
                continue
            yield ltype or "3d-model", item
            count += 1
            if limit and count >= limit:
                return


def claim_all(types=None, limit: int = 0, interval_s: float = 1.0,
              pause_event=None, progress_cb=None) -> dict:
    """逐个把所有可领取的 Quixel 素材加入库。

    注意：Fab 已下线批量端点 `/i/entitlements/quixel/claim-assets`（返回 404），
    前端改用逐条 `POST /i/listings/{uid}/add-to-library`，这里照此实现。
    """
    cookies = _load_cookies()
    if not cookies:
        return {"ok": False, "status": 0, "body": "未读取登录态", "user": None}
    if _cancel.is_set():
        return {"ok": False, "status": 0, "body": "已取消", "user": None}

    log("入库准备: 正在校验登录态...")
    try:
        st, body, _ = _request(ME_URL, cookies)
    except Exception as e:
        msg = f"校验登录态失败: {e}"
        log("[失败] " + msg)
        return {"ok": False, "status": 0, "body": msg, "user": None, "errors": [msg]}
    if st != 200:
        return {"ok": False, "status": st, "body": "登录态失效，请重新读取登录态", "user": None}
    try:
        who_user = json.loads(body)
        who = _user_label(who_user)
    except Exception:
        who_user = {}
        who = "已登录账号"
    log(f"登录态有效（{who}），正在获取 CSRF...")
    try:
        _request(CSRF_URL, cookies)
    except Exception as e:
        msg = f"获取 CSRF 失败: {e}"
        log("[失败] " + msg)
        return {"ok": False, "status": 0, "body": msg, "user": None, "errors": [msg]}
    csrf = next((c["value"] for c in cookies if c.get("name") == "fab_csrftoken"), "")

    state = _load_claim_state()
    library_total = _added_total_in_state(state)  # 本机历史累计成功入库数
    stats = {"added": 0, "skip": 0, "error": 0, "total": 0}
    errors = []

    # 清单快照：首次自动建立；之后直接读取，从断点续跑，不再全量枚举
    q = _load_queue()
    if not _valid_queue(q, who_user, types):
        log("[清单] 无有效快照（首次运行 / 账号或类型变更），开始建立清单…")
        res = rebuild_queue(types, who_user, progress_cb)
        if not res.get("ok"):
            msg = f"建立清单失败: {res.get('error')}"
            log("[失败] " + msg)
            return {"ok": False, "status": 0, "body": msg, "user": None, "errors": [msg]}
        q = res["queue"]
    else:
        log(f"[清单] 读取快照: {len(q['items'])} 个待入库项，建立于 {q.get('built_at', '-')}。")

    items = q["items"]
    queue_total = len(items)
    cursor_uid = q.get("cursor_uid") or ""
    start_idx = 0
    if cursor_uid:
        for _i, _it in enumerate(items):
            if _it.get("uid") == cursor_uid:
                start_idx = _i + 1  # 从断点的下一个开始
                break
        if start_idx:
            log(f"[断点] 从快照第 {start_idx + 1}/{queue_total} 个继续（已跳过前 {start_idx} 个，零枚举请求）。")
        else:
            log("[断点] 断点 UID 不在当前快照中，从第 1 个开始（已入库的会自动跳过）。")
    failed = list(q.get("failed") or [])

    # 进度字段：断点位置 / 队列总数 / 快照时间
    queue_meta = {
        "queue_index": start_idx,
        "queue_total": queue_total,
        "queue_built_at": q.get("built_at", ""),
    }

    # 心跳日志：任何阶段卡住都能看到程序仍在运行，以及卡在哪一步
    started = time.monotonic()
    stage = ["领取中"]
    cur = [""]
    hb_stop = threading.Event()

    def _emit_progress(**extra):
        if not progress_cb:
            return
        info = {
            "stage": stage[0],
            "current": cur[0],
            "total": stats["total"],
            "added": stats["added"],
            "skip": stats["skip"],
            "error": stats["error"],
            "library_total": library_total,
            "elapsed": int(time.monotonic() - started),
            "paused": bool(pause_event is not None and pause_event.is_set()),
        }
        info.update(queue_meta)
        info.update(extra)
        try:
            progress_cb(info)
        except Exception:
            pass

    def _heartbeat():
        while not hb_stop.wait(10):
            if pause_event is not None and pause_event.is_set():
                continue
            elapsed = int(time.monotonic() - started)
            log(
                f"[运行中] 已运行 {elapsed}s | 阶段: {stage[0]} | "
                f"已处理 {stats['total']} | 新增 {stats['added']} 跳过 {stats['skip']} 失败 {stats['error']}"
            )
            _emit_progress()

    type_text = ", ".join(types) if types else "全部类型"
    log(f"CSRF 就绪，开始从快照入库（{type_text}；本次上限: {limit or '全部'}；快照共 {queue_total} 个）。")
    threading.Thread(target=_heartbeat, daemon=True).start()

    def _advance_cursor(uid, title, reason=""):
        """处理完一个即推进断点并落盘（按 UID 定位，不依赖数字序号）。"""
        q["cursor_uid"] = uid
        q["cursor_index"] = queue_meta["queue_index"]
        q["failed"] = failed[-200:]  # 失败记录保留最近 200 条
        _save_queue(q)

    def _record_failure(uid, title, reason):
        failed.append({"uid": uid, "title": title, "reason": reason,
                       "time": time.strftime("%Y-%m-%d %H:%M:%S")})

    try:
        for idx in range(start_idx, queue_total):
            item = items[idx]
            queue_meta["queue_index"] = idx + 1
            if limit and stats["total"] >= limit:
                log(f"[数量上限] 本次已处理 {stats['total']} 个，达到上限 {limit}；断点已保存，下次从此处继续。")
                break
            if _cancel.is_set():
                break
            # 暂停：停在当前素材边界，点“继续”后接着处理同一个素材
            paused_notified = False
            while pause_event is not None and pause_event.is_set():
                if _cancel.is_set():
                    break
                if not paused_notified:
                    stage[0] = "已暂停"
                    log("[已暂停] 等待点“继续”后从当前素材接着入库。")
                    _emit_progress()
                    paused_notified = True
                time.sleep(0.3)
            if paused_notified and not _cancel.is_set():
                stage[0] = f"领取中（{lt}）"
                log("[已继续] 从当前素材接着入库。")
                _emit_progress()
            if _cancel.is_set():
                break
            uid = item.get("uid")
            title = item.get("title") or uid
            lt = item.get("type") or "3d-model"
            cur[0] = title
            category = item.get("category") or "-"
            stats["total"] += 1
            stage[0] = f"领取中（{lt}）"
            _emit_progress()
            if uid in state["done"]:
                stats["skip"] += 1
                if stats["skip"] <= 3 or stats["skip"] % 25 == 0:
                    prev = state["done"][uid]
                    why = (
                        "已在库中" if prev.get("status") == 409
                        else "无免费 offer" if prev.get("reason") == "no-free-offer"
                        else "已记录"
                    )
                    log(f"[跳过] {title} | {why} | 累计跳过 {stats['skip']} 个")
                _advance_cursor(uid, title, "skip")
                continue

            # 详情：确认可领取 + 取免费 offer
            st2, body2, _ = _request(f"{BASE}/i/listings/{uid}", cookies)
            if st2 != 200:
                stats["error"] += 1
                msg = f"{title}: 详情 HTTP {st2}"
                errors.append(msg)
                _record_failure(uid, title, msg)
                _advance_cursor(uid, title, msg)
                if len(errors) <= 10:
                    log(f"[失败] {msg}")
                _emit_progress()
                continue
            try:
                detail = json.loads(body2)
            except Exception:
                stats["error"] += 1
                msg = f"{title}: 详情解析失败"
                errors.append(msg)
                _record_failure(uid, title, msg)
                _advance_cursor(uid, title, msg)
                if len(errors) <= 10:
                    log(f"[失败] {msg}")
                _emit_progress()
                continue
            offer = _pick_free_offer(detail)
            if not offer:
                stats["skip"] += 1
                state["done"][uid] = {"title": title, "reason": "no-free-offer"}
                _advance_cursor(uid, title, "no-free-offer")
                _emit_progress()
                continue

            headers = {
                "X-CsrfToken": csrf,
                "Content-Type": "application/json",
                "Referer": f"{BASE}/listings/{uid}",
                "Origin": BASE,
            }
            payload = json.dumps({"offer_id": offer}).encode("utf-8")
            st3, resp3, _ = _request(
                f"{BASE}/i/listings/{uid}/add-to-library", cookies,
                method="POST", headers=headers, data=payload, timeout=60,
            )
            if 200 <= st3 < 300 or st3 == 409:  # 409 = 已在库中
                if st3 == 409:
                    stats["skip"] += 1
                    state["done"][uid] = {"title": title, "status": st3}
                else:
                    stats["added"] += 1
                    library_total += 1
                    now = time.strftime("%Y-%m-%d %H:%M:%S")
                    state["done"][uid] = {
                        "title": title, "status": st3, "type": lt,
                        "category": category, "claimed_at": now,
                    }
                    log(
                        f"[入库成功] {title} | 类型: {lt} | 分类: {category} | UID: {uid} | "
                        f"本次运行第 {stats['added']} 个 | 本机累计第 {library_total} 个 | 时间: {now}"
                    )
                _advance_cursor(uid, title, str(st3))
            else:
                stats["error"] += 1
                msg = f"{title}: HTTP {st3} {resp3[:120]}"
                errors.append(msg)
                _record_failure(uid, title, msg)
                _advance_cursor(uid, title, msg)
                if len(errors) <= 10:
                    log(f"[失败] {msg}")
            if stats["total"] % 10 == 0:
                log(f"进度 {stats['total']}/{queue_total} | 新增 {stats['added']} 跳过 {stats['skip']} 失败 {stats['error']}")
                _save_claim_state(state)
            _emit_progress()

            end = time.monotonic() + max(0.2, interval_s)
            while time.monotonic() < end:
                if _cancel.is_set():
                    break
                if pause_event is not None and pause_event.is_set():
                    break
                time.sleep(min(0.2, end - time.monotonic()))
    except Exception as e:
        msg = f"运行异常: {e}"
        log("[异常中断] " + msg + "；已完成部分已保存。")
        errors.append(msg)
        stats["error"] += 1
    finally:
        hb_stop.set()
        _save_claim_state(state)
        q["failed"] = failed[-200:]
        _save_queue(q)

    if start_idx + stats["total"] >= queue_total and not _cancel.is_set():
        log(f"[清单] 快照已全部处理完成（{queue_total}/{queue_total}）。如需领取新上架素材，请点“重建清单”。")

    log(
        f"入库完成: 新增 {stats['added']} | 跳过 {stats['skip']} | 失败 {stats['error']} | 共 {stats['total']}"
        f" | 本次运行新增 {stats['added']} 个 | 本机累计入库 {library_total} 个"
        f" | 清单进度 {queue_meta['queue_index']}/{queue_total}"
    )
    if _cancel.is_set():
        log("已按“停止”指令中断；已完成部分已保存。")
    for e in errors[:10]:
        log("  FAIL " + e)
    user_after = None
    try:
        user_after = check_session().get("user")
    except Exception:
        pass
    ok = stats["error"] == 0 and not errors
    stage[0] = "已完成" if ok else "已中断"
    _emit_progress(done=True, ok=ok)
    return {
        "ok": ok,
        "status": 200 if ok else 207,
        "body": json.dumps(stats, ensure_ascii=False),
        "user": user_after,
        "stats": stats,
        "library_total": library_total,
        "errors": errors[:20],
        "queue_index": queue_meta["queue_index"],
        "queue_total": queue_total,
        "queue_built_at": q.get("built_at", ""),
        "failed": failed[-200:],
    }


def open_library() -> None:
    import webbrowser
    webbrowser.open(LIBRARY_URL)


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "open":
        launch_login_browser()
    elif cmd == "read":
        print(json.dumps(read_browser_cookies(), ensure_ascii=False, indent=2))
    elif cmd == "profile":
        print(json.dumps(read_profile_cookies(), ensure_ascii=False, indent=2))
    elif cmd == "claim":
        limit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
        interval = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
        print(json.dumps(claim_all(limit=limit, interval_s=interval), ensure_ascii=False, indent=2))
    elif cmd == "rebuild":
        limit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
        print(json.dumps(rebuild_queue(), ensure_ascii=False, indent=2))
    elif cmd == "queue":
        print(json.dumps(queue_info(), ensure_ascii=False, indent=2))
    elif cmd == "claim-reset":
        if _claim_state_path().exists():
            _claim_state_path().unlink()
        if _queue_path().exists():
            _queue_path().unlink()
        print("入库状态与清单快照已清空")
    else:
        info = check_session()
        print(json.dumps({
            "ok": info["ok"],
            "user": _user_label(info["user"]) if info["user"] else None,
            "claimed": info["claimed"],
            "error": info["error"],
        }, ensure_ascii=False, indent=2))
