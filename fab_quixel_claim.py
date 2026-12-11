#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""兼容入口：实际实现见 fab_cdp_claim.py（借用户浏览器登录态）。"""

import json
import sys

from fab_cdp_claim import (
    BASE, ME_URL, CSRF_URL, CLAIM_URL, LIBRARY_URL,
    set_log_callback, set_cancel_event, log,
    base_dir, cookie_file, profile_dir, clear_session, edge_path,
    launch_login_browser, read_browser_cookies,
    check_session, claim_all, open_library, _user_label,
)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "open":
        launch_login_browser()
    elif cmd == "read":
        print(json.dumps(read_browser_cookies(), ensure_ascii=False, indent=2))
    elif cmd == "claim":
        print(json.dumps(claim_all(), ensure_ascii=False, indent=2))
    else:
        info = check_session()
        print(json.dumps({
            "ok": info["ok"],
            "user": _user_label(info["user"]) if info["user"] else None,
            "claimed": info["claimed"],
            "error": info["error"],
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
