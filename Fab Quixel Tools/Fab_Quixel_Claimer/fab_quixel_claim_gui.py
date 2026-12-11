#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fab Quixel 一键入库 - 图形界面（借用户自己的浏览器登录态）。

流程：
  1) 点“打开登录窗口”→ 启动独立 Edge/Chrome（关闭本程序不会关闭浏览器）→ 用户手动登录 Fab
  2) 点“读取登录态”（CDP）或“从配置读取”或“粘贴 Cookie”导入登录态
  3) 点“一键入库”→ 弹窗确认 → 调用 Fab 批量领取接口
"""

import queue
import threading

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QApplication, QGroupBox, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QProgressBar, QPushButton, QTextEdit, QVBoxLayout, QWidget, QInputDialog,
    QSpinBox, QDoubleSpinBox, QCheckBox,
)

import fab_cdp_claim as C


class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Fab Quixel 一键入库")
        self.resize(820, 700)
        self.setMinimumSize(740, 620)

        self.q = queue.Queue()
        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()
        self.busy = False
        self.user = None
        self.claimed = None
        self.claim_args = None
        self.last_claim_args = None
        self.last_result = None

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        info = QGroupBox("账号状态")
        grid = QVBoxLayout(info)
        self.login_label = QLabel("登录状态: 检测中...")
        self.user_label = QLabel("账号: -")
        self.claim_label = QLabel("Quixel 领取状态: -")
        for w in (self.login_label, self.user_label, self.claim_label):
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(w)
        root.addWidget(info)

        hint = QLabel(
            "说明：点“打开登录窗口”会启动一个普通浏览器（不带调试端口，不易被风控）。\n"
            "在该窗口登录 Fab/Epic → 关闭该浏览器窗口 → 回程序点“读取登录态”即可。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#555;")
        root.addWidget(hint)

        btn1 = QHBoxLayout()
        self.open_btn = QPushButton("1. 打开登录窗口")
        self.open_btn.clicked.connect(self._on_open)
        self.read_btn = QPushButton("2. 读取登录态")
        self.read_btn.clicked.connect(self._on_read)
        self.profile_btn = QPushButton("从配置读取")
        self.profile_btn.clicked.connect(self._on_profile)
        self.paste_btn = QPushButton("粘贴 Cookie")
        self.paste_btn.clicked.connect(self._on_paste)
        for w in (self.open_btn, self.read_btn, self.profile_btn, self.paste_btn):
            btn1.addWidget(w)
        root.addLayout(btn1)

        detect_row = QHBoxLayout()
        detect_row.addWidget(QLabel("检测间隔（秒）："))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 60)
        self.interval_spin.setValue(3)
        self.interval_spin.setToolTip("数值越大越保守，不易被站点误判为自动化；建议 3-10 秒。")
        detect_row.addWidget(self.interval_spin)
        detect_row.addWidget(QLabel("（登录完成后请关闭浏览器窗口，程序按此间隔自动检测）"))
        detect_row.addStretch(1)
        root.addLayout(detect_row)

        # 入库参数
        cfg = QHBoxLayout()
        cfg.addWidget(QLabel("入库数量上限（0=全部）："))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(0, 100000)
        self.limit_spin.setValue(0)
        cfg.addWidget(self.limit_spin)
        cfg.addWidget(QLabel("入库间隔（秒）："))
        self.claim_interval = QDoubleSpinBox()
        self.claim_interval.setRange(0.2, 30.0)
        self.claim_interval.setSingleStep(0.5)
        self.claim_interval.setValue(1.0)
        cfg.addWidget(self.claim_interval)
        cfg.addStretch(1)
        root.addLayout(cfg)

        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("素材类型："))
        self.type_boxes = {}
        for code, label in [("3d-model", "3D模型"), ("material", "材质"), ("decal", "贴花"), ("brush", "笔刷")]:
            cb = QCheckBox(label)
            cb.setChecked(True)
            self.type_boxes[code] = cb
            type_row.addWidget(cb)
        type_row.addStretch(1)
        root.addLayout(type_row)

        btn_refresh = QHBoxLayout()
        self.refresh_btn = QPushButton("刷新状态")
        self.refresh_btn.clicked.connect(self._on_check)
        self.open_browser_only_btn = QPushButton("重新打开登录窗口")
        self.open_browser_only_btn.clicked.connect(self._on_open)
        btn_refresh.addWidget(self.refresh_btn)
        btn_refresh.addWidget(self.open_browser_only_btn)
        root.addLayout(btn_refresh)

        btn2 = QHBoxLayout()
        self.claim_btn = QPushButton("3. 一键入库（领取全部 Quixel 素材）")
        self.claim_btn.setStyleSheet("QPushButton{background:#2d7ff9;color:white;font-weight:bold;padding:7px 12px;}")
        self.claim_btn.clicked.connect(self._on_claim)
        self.pause_btn = QPushButton("暂停")
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self._on_pause)
        self.resume_btn = QPushButton("继续")
        self.resume_btn.setEnabled(False)
        self.resume_btn.clicked.connect(self._on_resume)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        for w in (self.claim_btn, self.pause_btn, self.resume_btn, self.stop_btn):
            btn2.addWidget(w)
        root.addLayout(btn2)

        queue_btn = QPushButton("重建清单（全量枚举，新素材上架后用）")
        queue_btn.setToolTip("首次入库会自动建立清单；之后重启直接读清单从断点续跑。\n仅当 Fab 上新素材需要纳入时才手动重建。")
        queue_btn.clicked.connect(self._on_rebuild)
        self.rebuild_btn = queue_btn
        btn_q = QHBoxLayout()
        btn_q.addWidget(queue_btn)
        btn_q.addStretch(1)
        root.addLayout(btn_q)

        btn3 = QHBoxLayout()
        lib_btn = QPushButton("打开 Fab 库")
        lib_btn.clicked.connect(lambda: C.open_library())
        clear_btn = QPushButton("清空日志")
        clear_btn.clicked.connect(lambda: self.log_text.clear())
        btn3.addWidget(lib_btn)
        btn3.addWidget(clear_btn)
        btn3.addStretch(1)
        root.addLayout(btn3)

        # 日志之外的当前进度展示
        live = QGroupBox("当前入库进度")
        live_layout = QVBoxLayout(live)
        self.live_state = QLabel("状态: 就绪")
        self.live_current = QLabel("当前素材: -")
        self.live_counts = QLabel("已处理 0 | 本次新增 0 跳过 0 失败 0 | 本机累计 0 | 已运行 0s")
        self.live_queue = QLabel("清单: 未建立（首次入库自动建立）")
        for w in (self.live_state, self.live_current, self.live_counts, self.live_queue):
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            live_layout.addWidget(w)
        root.addWidget(live)

        prog = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status_label = QLabel("就绪")
        self.status_label.setMinimumWidth(170)
        self.status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        prog.addWidget(self.progress, 1)
        prog.addWidget(self.status_label)
        root.addLayout(prog)

        log_box = QGroupBox("运行日志")
        log_layout = QVBoxLayout(log_box)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        log_layout.addWidget(self.log_text)
        root.addWidget(log_box, 1)

        self._log("用法：① 打开登录窗口 → 在窗口中手动登录 Fab/Epic → 关闭浏览器窗口 → ② 读取登录态 → ③ 一键入库。")
        self._log("读取登录态按“检测间隔”轮询，间隔调大可降低被风控误判的概率。")
        self._log("若读取失败：可点“从配置读取”（浏览器已登录过即可），或点“粘贴 Cookie”手动导入。")
        self._log("登录态只保存在本机，不会上传。领取前一定会弹窗确认。")
        self._show_queue_summary()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(100)
        QTimer.singleShot(0, self._on_check)

    # ---------- UI ----------
    def _log(self, text):
        self.log_text.append(str(text))

    def _sync_buttons(self):
        busy = self.busy
        paused = self.pause_event.is_set()
        for w in (self.open_btn, self.read_btn, self.profile_btn, self.paste_btn,
                  self.refresh_btn, self.open_browser_only_btn, self.claim_btn,
                  self.rebuild_btn):
            w.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)
        self.pause_btn.setEnabled(busy and not paused)
        self.resume_btn.setEnabled((busy and paused) or (not busy and self.last_claim_args is not None))

    def _set_busy(self, busy, text=""):
        self.busy = busy
        self._sync_buttons()
        self.status_label.setText(text or ("运行中..." if busy else "就绪"))
        self.progress.setRange(0, 0 if busy else 100)
        if not busy:
            self.progress.setValue(0)

    def _update_progress(self, info):
        info = info or {}
        if info.get("paused"):
            state = "已暂停"
        elif info.get("done"):
            state = "已完成" if info.get("ok") else "已中断"
        else:
            state = info.get("stage") or "就绪"
        self.live_state.setText("状态: " + str(state))
        self.live_current.setText("当前素材: " + str(info.get("current") or "-"))
        self.live_counts.setText(
            f"已处理 {info.get('total', 0)} | 本次新增 {info.get('added', 0)} "
            f"跳过 {info.get('skip', 0)} 失败 {info.get('error', 0)} | "
            f"本机累计 {info.get('library_total', 0)} | 已运行 {info.get('elapsed', 0)}s"
        )
        qt = info.get("queue_total")
        if qt:
            self.live_queue.setText(
                f"清单: 断点 {info.get('queue_index', 0)}/{qt} | "
                f"建立于 {info.get('queue_built_at') or '-'}"
            )
        elif info.get("rebuilding"):
            self.live_queue.setText(f"清单: 正在建立… 已枚举 {info.get('pages', 0)} 页 / {info.get('count', 0)} 个")

    def _show_queue_summary(self):
        """启动时/刷新后显示本地快照摘要，确认程序将读哪份清单。"""
        try:
            qi = C.queue_info()
        except Exception:
            return
        if not qi.get("ok"):
            self.live_queue.setText("清单: 未建立（首次入库会自动全量枚举建立）")
            return
        pct = round((qi.get("cursor_index") or 0) / qi["total"] * 100) if qi["total"] else 0
        who = qi.get("user_label") or qi.get("account") or "-"
        self.live_queue.setText(
            f"清单: 断点 {qi.get('cursor_index', 0)}/{qi['total']}（{pct}%）| "
            f"账号 {who} | 建立于 {qi.get('built_at', '-')}"
        )

    def _update_status(self, info=None):
        if info is not None:
            self.user = info.get("user")
            self.claimed = info.get("claimed")
        self._show_queue_summary()
        ok = bool(self.user)
        self.login_label.setText("登录状态: " + ("已登录" if ok else "未登录"))
        self.user_label.setText("账号: " + (C._user_label(self.user) if ok else "-"))
        if self.claimed is True:
            text = "Quixel 领取状态: 已领取（新素材上架后可再领一次）"
        elif self.claimed is False:
            text = "Quixel 领取状态: 未领取"
        else:
            text = "Quixel 领取状态: 未知"
        self.claim_label.setText(text)

    # ---------- 事件 ----------
    def _on_open(self):
        if self.busy:
            return
        try:
            C.launch_login_browser()
            self.status_label.setText("浏览器已打开")
        except Exception as e:
            QMessageBox.critical(self, "打开失败", str(e))

    def _on_check(self):
        if self.busy:
            return
        self._set_busy(True, "检测登录态...")
        self._run(self._check_worker)

    def _on_read(self):
        if self.busy:
            return
        ans = QMessageBox.information(
            self, "读取登录态",
            "请确认：已在一个普通浏览器窗口中登录 Fab/Epic，并已关闭该窗口。\n\n"
            "程序会按设定的检测间隔自动读取登录态；点“停止”可中止等待。",
            QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Ok,
        )
        if ans != QMessageBox.Ok:
            return
        self.cancel_event.clear()
        self._set_busy(True, "等待读取登录态...")
        self._run(self._read_worker)

    def _on_profile(self):
        if self.busy:
            return
        self.cancel_event.clear()
        self._set_busy(True, "从配置读取...")
        self._run(self._profile_worker)

    def _on_paste(self):
        if self.busy:
            return
        ans = QMessageBox.information(
            self, "手动粘贴 Cookie",
            "在已登录 Fab 的浏览器中：按 F12 → Network（网络）→ 刷新页面 →\n"
            "点任意 fab.com 请求 → Headers → 找到 Cookie: 一行，复制整行值。\n\n"
            "也可以粘贴浏览器扩展导出的 cookies.json 内容。",
            QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Ok,
        )
        if ans != QMessageBox.Ok:
            return
        text, ok = QInputDialog.getMultiLineText(self, "粘贴 Cookie", "Cookie 字符串 / JSON:")
        if not ok or not (text or "").strip():
            return
        try:
            res = C.parse_manual_cookie(text)
            if res.get("ok"):
                self._log(f"已导入手动粘贴的 Cookie（{res['count']} 项）。")
                self._set_busy(True, "检测登录态...")
                self._run(self._check_worker)
            else:
                QMessageBox.warning(self, "导入失败", str(res.get("error")))
        except Exception as e:
            QMessageBox.critical(self, "导入失败", str(e))

    def _on_claim(self):
        if self.busy:
            return
        if not self.user:
            QMessageBox.information(self, "未登录", "请先导入登录态（读取/配置/粘贴），并确认账号状态为已登录。")
            return
        types = [c for c, cb in self.type_boxes.items() if cb.isChecked()]
        if not types:
            QMessageBox.information(self, "未选类型", "请至少勾选一种素材类型。")
            return
        limit = self.limit_spin.value()
        extra = ""
        if self.claimed is True:
            extra = "\n注意：记录显示曾领取过；已入库素材会自动跳过。"
        msg = (
            "即将把 Fab 上可领取的 Quixel Megascans 素材逐个加入你的 Epic 账户库。\n\n"
            f"类型: {', '.join(types)}\n"
            f"数量上限: {limit or '不限'}（已入库的会自动跳过）\n"
            f"请求间隔: {self.claim_interval.value():g} 秒（调大可降低风控风险）\n\n"
            "领取后永久归该账户所有，无法撤销。\n"
            + extra +
            "\n确认后立即执行。"
        )
        ans = QMessageBox.question(self, "确认入库", msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            self._log("用户取消，未执行入库。")
            return
        self._start_claim(types, limit, float(self.claim_interval.value()))

    def _start_claim(self, types, limit, interval):
        self.cancel_event.clear()
        self.pause_event.clear()
        self.claim_args = (types, limit, interval, self.pause_event)
        self.last_claim_args = (types, limit, interval)
        self._set_busy(True, "正在入库...")
        self._update_progress({"stage": "准备中", "current": "-", "total": 0,
                               "added": 0, "skip": 0, "error": 0,
                               "library_total": 0, "elapsed": 0, "rebuilding": False})
        self._log("用户确认，开始入库（首次会自动建清单，之后从断点续跑）。")
        self._run(self._claim_worker)

    def _on_pause(self):
        if not self.busy or self.pause_event.is_set():
            return
        self.pause_event.set()
        self._sync_buttons()
        self.status_label.setText("已暂停")
        self.live_state.setText("状态: 已暂停（等待继续）")
        self._log("[暂停] 当前素材处理完后停下；点“继续”从该素材接着入库。")

    def _on_resume(self):
        if self.busy:
            if not self.pause_event.is_set():
                return
            self.pause_event.clear()
            self._sync_buttons()
            self.status_label.setText("正在入库")
            self._log("[继续] 恢复当前运行。")
            return
        if not self.last_claim_args:
            QMessageBox.information(self, "无法继续", "还没有可继续的入库任务，请先点“一键入库”。")
            return
        types, limit, interval = self.last_claim_args
        self._log("[继续] 上一次运行已结束，按相同参数重新入库；已入库素材自动跳过。")
        self._start_claim(types, limit, interval)

    def _on_stop(self):
        if self.busy:
            self.cancel_event.set()
            self.status_label.setText("正在停止...")

    def _on_rebuild(self):
        if self.busy:
            return
        ans = QMessageBox.question(
            self, "重建清单",
            "将重新全量枚举 Fab 上的 Quixel 素材，更新待入库清单。\n\n"
            "· 首次入库会自动建立清单，无需手动重建\n"
            "· 仅在有新素材上架、想纳入清单时才需要重建\n"
            "· 重建较慢，期间可点“停止”中止（不会写入半份清单）\n\n"
            "已入库的素材不会重复加入。确认重建？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self.cancel_event.clear()
        self._set_busy(True, "重建清单中...")
        self._update_progress({"stage": "重建清单", "rebuilding": True})
        self._log("开始重建清单（全量枚举，仅此阶段较慢）…")
        self._run(self._rebuild_worker)

    # ---------- 后台 ----------
    def _run(self, fn):
        C.set_log_callback(lambda line: self.q.put(("log", line)))
        C.set_cancel_event(self.cancel_event)
        threading.Thread(target=fn, daemon=True).start()

    def _check_worker(self):
        try:
            self.q.put(("check", C.check_session()))
        except Exception as e:
            self.q.put(("error", str(e)))

    def _read_worker(self):
        try:
            interval = float(self.interval_spin.value())
            res = C.read_browser_cookies(timeout_s=300, interval_s=interval)
            self.q.put(("read", res))
        except Exception as e:
            self.q.put(("error", str(e)))

    def _profile_worker(self):
        try:
            res = C.read_profile_cookies()
            self.q.put(("read", res))
        except Exception as e:
            self.q.put(("error", str(e)))

    def _rebuild_worker(self):
        try:
            res = C.rebuild_queue(progress_cb=lambda info: self.q.put(("progress", dict(info, rebuilding=True))))
            self.q.put(("rebuild", res))
        except Exception as e:
            self.q.put(("error", str(e)))

    def _claim_worker(self):
        try:
            types, limit, interval, pause = getattr(self, "claim_args", (None, 0, 1.0, self.pause_event))
            res = C.claim_all(
                types=types, limit=limit, interval_s=interval, pause_event=pause,
                progress_cb=lambda info: self.q.put(("progress", info)),
            )
            self.q.put(("claim", res))
        except Exception as e:
            self.q.put(("error", str(e)))

    # ---------- 消息 ----------
    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "log":
                    self._log(msg[1])
                elif kind == "progress":
                    self._update_progress(msg[1])
                elif kind == "check":
                    info = msg[1]
                    was_busy = self.busy
                    prev_status = self.status_label.text()
                    self._set_busy(False)
                    self._update_status(info)
                    self.status_label.setText("检测完成" if was_busy else prev_status)
                    if not info.get("ok"):
                        self._log("登录态检测: " + str(info.get("error")))
                elif kind == "rebuild":
                    res = msg[1]
                    self._set_busy(False)
                    if res.get("ok"):
                        self.live_queue.setText(
                            f"清单: 断点 0/{res.get('count', 0)} | 建立于 {res.get('built_at', '-')}"
                        )
                        self.status_label.setText("清单已重建")
                        QMessageBox.information(
                            self, "清单已重建",
                            f"待入库 {res.get('count', 0)} 个素材。\n\n"
                            "现在点“一键入库”即从第 1 个开始；之后重启都会从断点继续。",
                        )
                    else:
                        self.status_label.setText("重建未完成")
                        QMessageBox.warning(self, "重建未完成", str(res.get("error")))
                elif kind == "read":
                    res = msg[1]
                    self._set_busy(False)
                    if res.get("ok"):
                        self._log("登录态导入成功，正在检测账号...")
                        threading.Thread(target=self._check_worker, daemon=True).start()
                    else:
                        self.status_label.setText("读取失败")
                        QMessageBox.warning(self, "读取失败", str(res.get("error")))
                elif kind == "claim":
                    res = msg[1]
                    self.last_result = res
                    self._set_busy(False)
                    self._update_progress({
                        "stage": "已完成" if res.get("ok") else "已中断",
                        "current": "-",
                        "done": True,
                        "ok": res.get("ok"),
                        "total": (res.get("stats") or {}).get("total", 0),
                        "added": (res.get("stats") or {}).get("added", 0),
                        "skip": (res.get("stats") or {}).get("skip", 0),
                        "error": (res.get("stats") or {}).get("error", 0),
                        "library_total": res.get("library_total", 0),
                        "elapsed": 0,
                        "queue_index": res.get("queue_index", 0),
                        "queue_total": res.get("queue_total", 0),
                        "queue_built_at": res.get("queue_built_at", ""),
                    })
                    threading.Thread(target=self._check_worker, daemon=True).start()
                    stats = res.get("stats") or {}
                    detail = (
                        f"新增 {stats.get('added', 0)} | 跳过 {stats.get('skip', 0)} | "
                        f"失败 {stats.get('error', 0)} | 共 {stats.get('total', 0)}\n"
                        f"本次运行新增 {stats.get('added', 0)} 个 | 本机累计入库 {res.get('library_total', 0)} 个\n"
                        f"清单进度 {res.get('queue_index', 0)}/{res.get('queue_total', 0)}"
                    )
                    if res.get("failed"):
                        detail += f"\n\n本次失败 {len(res['failed'])} 个已记入清单，重启会自动跳过它们。"
                    if res.get("ok"):
                        self.last_claim_args = None
                        self._sync_buttons()
                        self.status_label.setText("入库完成")
                        QMessageBox.information(
                            self, "入库完成",
                            detail + "\n\n前往 Fab 库确认:\nhttps://www.fab.com/library",
                        )
                    else:
                        self.status_label.setText("已中断，可点“继续”")
                        errs = "\n".join(str(e) for e in (res.get("errors") or [])[:8])
                        QMessageBox.warning(
                            self, "入库已中断",
                            detail + "\n\n已完成的入库会保留；点“继续”按相同参数接着跑。"
                            + ("\n\n失败明细:\n" + errs if errs else ""),
                        )
                elif kind == "error":
                    self._set_busy(False)
                    self.status_label.setText("出错")
                    QMessageBox.critical(self, "运行错误", msg[1])
        except queue.Empty:
            pass


def main():
    app = QApplication([])
    app.setApplicationName("Fab Quixel 一键入库")
    w = App()
    w.show()
    app.exec()


if __name__ == "__main__":
    main()
