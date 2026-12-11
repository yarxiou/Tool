#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fab Quixel Megascans 下载器 - 图形界面

下载前会先读取素材清单并弹出确认框；只有点击“确认下载”后才开始下载。
"""

import os
import queue
import threading
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar,
    QPushButton, QSpinBox, QTextEdit, QVBoxLayout, QWidget,
)

import fab_megascans_downloader as D

TYPE_LABELS = {
    "3d-model": "3D 模型",
    "material": "材质 / 贴图",
    "decal": "贴花",
    "brush": "笔刷",
}
QUALITIES = ["raw", "4k", "2k", "1k", "high", "mid", "low"]
FORMATS = ["自动", "fbx", "texture-set", "gltf", "converted-files", "image", "additional-files", "z-brush"]


class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Fab Megascans 下载器")
        self.resize(920, 740)
        self.setMinimumSize(820, 640)

        self.q = queue.Queue()
        self.cancel_event = threading.Event()
        self.busy = False
        self.pending_confirm = False
        self.listings = []
        self.current_cfg = None
        D.set_cancel_event(self.cancel_event)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # 输出目录
        out_box = QGroupBox("输出目录")
        out_layout = QHBoxLayout(out_box)
        self.folder_edit = QLineEdit(str(Path.home() / "Downloads" / "Quixel_Megascans"))
        browse_btn = QPushButton("浏览...")
        browse_btn.clicked.connect(self._browse)
        open_btn = QPushButton("打开目录")
        open_btn.clicked.connect(self._open_folder)
        out_layout.addWidget(self.folder_edit, 1)
        out_layout.addWidget(browse_btn)
        out_layout.addWidget(open_btn)
        root.addWidget(out_box)

        # 素材类型
        type_box = QGroupBox("素材类型")
        type_layout = QHBoxLayout(type_box)
        self.type_checks = {}
        for code, label in TYPE_LABELS.items():
            cb = QCheckBox(f"{label} ({code})")
            cb.setChecked(True)
            self.type_checks[code] = cb
            type_layout.addWidget(cb)
        type_layout.addStretch(1)
        root.addWidget(type_box)

        # 参数
        opt_box = QGroupBox("下载参数")
        grid = QHBoxLayout(opt_box)

        def field(label, widget):
            col = QVBoxLayout()
            col.addWidget(QLabel(label))
            col.addWidget(widget)
            return col

        self.quality_combo = QComboBox()
        self.quality_combo.addItems(QUALITIES)
        self.format_combo = QComboBox()
        self.format_combo.addItems(FORMATS)
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(0, 1000000)
        self.limit_spin.setValue(0)
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 16)
        self.workers_spin.setValue(4)
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0, 10)
        self.delay_spin.setDecimals(2)
        self.delay_spin.setValue(0.25)
        self.retries_spin = QSpinBox()
        self.retries_spin.setRange(1, 10)
        self.retries_spin.setValue(4)
        self.free_spin = QDoubleSpinBox()
        self.free_spin.setRange(0, 10000)
        self.free_spin.setDecimals(0)
        self.free_spin.setValue(20)

        for w in (field("画质", self.quality_combo), field("格式", self.format_combo),
                  field("最多数量 (0=不限)", self.limit_spin), field("并发数", self.workers_spin),
                  field("请求间隔(秒)", self.delay_spin), field("重试次数", self.retries_spin),
                  field("最小剩余空间(GB)", self.free_spin)):
            grid.addLayout(w)
        root.addWidget(opt_box)

        # 按钮
        btn_layout = QHBoxLayout()
        self.start_btn = QPushButton("读取清单并确认下载")
        self.start_btn.setStyleSheet("QPushButton{background:#2d7ff9;color:white;font-weight:bold;padding:7px 14px;}")
        self.start_btn.clicked.connect(self._on_start)
        preview_btn = QPushButton("仅预览清单")
        preview_btn.clicked.connect(self._on_preview_only)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        rescan_btn = QPushButton("重新检测目录")
        rescan_btn.clicked.connect(self._on_rescan)
        clear_btn = QPushButton("清空日志")
        clear_btn.clicked.connect(self._clear_log)
        btn_layout.addWidget(self.start_btn)
        btn_layout.addWidget(preview_btn)
        btn_layout.addWidget(self.stop_btn)
        btn_layout.addWidget(rescan_btn)
        btn_layout.addWidget(clear_btn)
        btn_layout.addStretch(1)
        root.addLayout(btn_layout)

        # 进度
        prog_layout = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status_label = QLabel("就绪")
        self.status_label.setMinimumWidth(230)
        self.status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        prog_layout.addWidget(self.progress, 1)
        prog_layout.addWidget(self.status_label)
        root.addLayout(prog_layout)

        # 日志
        log_box = QGroupBox("运行日志")
        log_layout = QVBoxLayout(log_box)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        log_layout.addWidget(self.log_text)
        root.addWidget(log_box, 1)

        self._log("提示：完整库约 2 万+ 素材、体积可达数 TB。点击“读取清单并确认下载”后才会开始下载。")

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(100)

    # ---------- UI 辅助 ----------
    def _log(self, text):
        self.log_text.append(text)

    def _browse(self):
        initial = self.folder_edit.text() or str(Path.home() / "Downloads")
        path = QFileDialog.getExistingDirectory(self, "选择输出目录", initial)
        if path:
            self.folder_edit.setText(path)

    def _open_folder(self):
        out = Path(self.folder_edit.text().strip()).expanduser()
        out.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(out))
        except Exception as e:
            QMessageBox.critical(self, "打开失败", str(e))

    def _clear_log(self):
        self.log_text.clear()

    def _on_rescan(self):
        if self.busy:
            return
        out = Path(self.folder_edit.text().strip()).expanduser()
        out.mkdir(parents=True, exist_ok=True)
        state = D.load_state(out)
        files, parts, stale = D.refresh_scan(out, state)
        D.save_state(out, state)
        self.status_label.setText(f"检测: {files} 文件 / {parts} 分片")
        QMessageBox.information(
            self, "目录检测完成",
            f"已下载文件: {files}\n未完成分片: {parts}\n清理失效记录: {stale}",
        )

    def _set_busy(self, busy):
        self.busy = busy
        self.start_btn.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)

    def _gather(self):
        folder = Path(self.folder_edit.text().strip()).expanduser()
        types = [t for t, cb in self.type_checks.items() if cb.isChecked()]
        if not types:
            raise ValueError("至少选择一种素材类型")
        fmt = self.format_combo.currentText().strip()
        fmt = None if fmt in ("", "自动") else fmt
        return SimpleNamespace(
            folder=str(folder), types=types,
            limit=int(self.limit_spin.value()),
            quality=self.quality_combo.currentText(),
            format=fmt,
            workers=int(self.workers_spin.value()),
            delay=float(self.delay_spin.value()),
            retries=int(self.retries_spin.value()),
            min_free_gb=float(self.free_spin.value()),
            dry_run=False, yes=True,
        )

    # ---------- 任务启动 ----------
    def _on_preview_only(self):
        if self.busy:
            return
        try:
            cfg = self._gather()
        except Exception as e:
            QMessageBox.critical(self, "参数错误", str(e))
            return
        self.pending_confirm = False
        self._start_worker(cfg, preview=True)

    def _on_start(self):
        if self.busy:
            return
        try:
            cfg = self._gather()
        except Exception as e:
            QMessageBox.critical(self, "参数错误", str(e))
            return
        self.pending_confirm = True
        self._start_worker(cfg, preview=True)

    def _on_stop(self):
        if not self.busy:
            return
        self.cancel_event.set()
        self.status_label.setText("正在停止...")

    def _start_worker(self, cfg, preview=False, listings=None):
        self.current_cfg = cfg
        self.cancel_event.clear()
        D.set_cancel_event(self.cancel_event)
        self._set_busy(True)
        self.progress.setValue(0)
        self.status_label.setText("读取清单..." if preview else "下载中...")
        out = Path(cfg.folder)
        out.mkdir(parents=True, exist_ok=True)
        state = D.load_state(out)

        if preview:
            pcfg = SimpleNamespace(**vars(cfg))
            pcfg.dry_run = True
            threading.Thread(target=self._preview_worker, args=(pcfg, out, state), daemon=True).start()
        else:
            threading.Thread(target=self._download_worker, args=(cfg, out, state, listings), daemon=True).start()

    # ---------- 后台线程 ----------
    def _preview_worker(self, cfg, out, state):
        try:
            D.set_cancel_event(self.cancel_event)
            D.set_log_callback(lambda line: self.q.put(("log", line)))
            stats, listings = D.run_job(cfg, out, state)
            self.q.put(("preview", stats, listings))
        except Exception as e:
            self.q.put(("error", str(e)))

    def _download_worker(self, cfg, out, state, listings):
        try:
            D.set_cancel_event(self.cancel_event)
            D.set_log_callback(lambda line: self.q.put(("log", line)))
            stats, _ = D.run_job(
                cfg, out, state,
                progress_cb=lambda n, total, s: self.q.put(("progress", n, total, s)),
                listings_override=listings,
            )
            self.q.put(("done", stats))
        except Exception as e:
            self.q.put(("error", str(e)))

    # ---------- 主线程队列 ----------
    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "log":
                    self._log(msg[1])
                elif kind == "progress":
                    n, total, stats = msg[1], msg[2], msg[3]
                    self.progress.setValue(int(n / total * 100) if total else 0)
                    self.status_label.setText(
                        f"{n}/{total} 成功{stats.get('ok', 0)} 失败{stats.get('error', 0)}"
                    )
                elif kind == "preview":
                    stats, listings = msg[1], msg[2]
                    self._set_busy(False)
                    if stats.get("error"):
                        self.status_label.setText("预览失败")
                        QMessageBox.critical(self, "预览失败", "磁盘空间或网络检查未通过，请查看日志。")
                    elif stats.get("cancel"):
                        self.status_label.setText("已取消")
                    else:
                        self.listings = listings
                        self.status_label.setText(f"清单 {len(listings)} 个")
                        if self.pending_confirm:
                            self._confirm_and_run(listings)
                elif kind == "done":
                    stats = msg[1]
                    self._set_busy(False)
                    done = stats.get("ok", 0)
                    skipped = sum(stats.get(k, 0) for k in ("skip-state", "skip-exists", "skip-found", "skip-moved"))
                    failed = stats.get("error", 0)
                    self.status_label.setText(f"完成 成功{done} 跳过{skipped} 失败{failed}")
                    QMessageBox.information(
                        self, "下载结束",
                        f"成功: {done}\n跳过: {skipped}\n失败: {failed}\n\n目录:\n{self.folder_edit.text()}",
                    )
                elif kind == "error":
                    self._set_busy(False)
                    self.status_label.setText("出错")
                    QMessageBox.critical(self, "运行错误", msg[1])
        except queue.Empty:
            pass

    def _confirm_and_run(self, listings):
        cfg = self.current_cfg or self._gather()
        names = "、".join(TYPE_LABELS.get(t, t) for t in cfg.types)
        msg = (
            f"即将下载 {len(listings)} 个素材。\n\n"
            f"输出目录: {cfg.folder}\n"
            f"类型: {names}\n"
            f"画质: {cfg.quality} | 格式: {cfg.format or '自动'} | 并发: {cfg.workers}\n\n"
            "下载量可能达数百 GB 甚至数 TB。\n"
            "确认后立即开始下载。"
        )
        answer = QMessageBox.question(
            self, "确认下载", msg,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            self.status_label.setText("已取消，未开始下载")
            self._log("用户取消，未开始下载。")
            return
        self._log(f"用户确认，开始下载 {len(listings)} 个素材。")
        self._start_worker(cfg, preview=False, listings=listings)


def main():
    app = QApplication([])
    app.setApplicationName("Fab Megascans 下载器")
    window = App()
    window.show()
    app.exec()


if __name__ == "__main__":
    main()
