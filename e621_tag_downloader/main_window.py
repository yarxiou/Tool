"""主窗口：串联标签抓取、筛选、预览、下载与部分下载。"""
import os
import re
from pathlib import Path

import config
from core import history
from core.api import E621Client
from core.downloader import DownloadManager
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QStatusBar,
    QVBoxLayout, QWidget,
)
from widgets.browser import BrowserWidget
from widgets.duplicate_dialog import DuplicateDialog
from widgets.settings import SettingsDialog
from widgets.tag_widgets import SelectedTags, TagBrowser


class Worker(QThread):
    progress = Signal(int, int, str)
    batch = Signal(list)
    recorded = Signal(tuple)
    done = Signal(tuple)
    error = Signal(str)

    def __init__(self, cfg: dict, kind: str, payload=None):
        super().__init__()
        self.cfg = cfg
        self.kind = kind
        self.payload = payload
        self._client = None
        self._manager = None

    def cancel_current(self) -> None:
        if self._client:
            self._client.cancel()
        if self._manager:
            self._manager.cancel()

    def run(self) -> None:
        try:
            if self.kind == "tags":
                self._client = E621Client(self.cfg)
                tags = self._client.fetch_tags(
                    progress=lambda a, b: self.progress.emit(a, b, "抓取标签"),
                    batch_cb=lambda batch: self.batch.emit(batch),
                )
                self.done.emit(("tags", tags))

            elif self.kind == "posts":
                self._client = E621Client(self.cfg)
                posts = self._client.fetch_all_posts(
                    self.payload,
                    progress=lambda n: self.progress.emit(n, 0, f"获取帖子 {n}"),
                )
                self.done.emit(("posts", posts))

            elif self.kind == "partial_posts":
                self._client = E621Client(self.cfg)
                posts = []
                ids = self.payload or []
                for i, pid in enumerate(ids, 1):
                    post = self._client.fetch_post_by_id(pid)
                    if post:
                        posts.append(post)
                    self.progress.emit(i, len(ids), f"解析所选链接 {i}/{len(ids)}")
                self.done.emit(("posts", posts))

            elif self.kind == "download":
                self._manager = DownloadManager(
                    self.cfg,
                    progress=lambda d, t, s: self.progress.emit(
                        d, t,
                        f"成功 {s['ok']} / 失败 {s['fail']} / 跳过 {s['skip']}",
                    ),
                    record=lambda post, path: self.recorded.emit(
                        (post.id, post.file_url, path)
                    ),
                )
                posts, directory, tag_string = self.payload
                stats = self._manager.run(posts, directory, tag_string)
                self.done.emit(("download", stats))
        except Exception as exc:
            self.error.emit(str(exc))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("e621 标签筛选下载器")
        self.resize(1400, 900)
        self.cfg = config.load()
        self._worker: Worker | None = None
        self._old_workers: list[Worker] = []
        self._post_action = None
        self._current_tag_string = ""
        self._current_name_prefix = ""
        self._current_is_partial = False
        self._posts_cache: list = []
        self.history = history.load()
        self._download_queue: list = []
        self._dup_dialog: DuplicateDialog | None = None

        self._build_ui()
        self._connect()
        self.browser.load_home()
        self._log("就绪。内置浏览器已打开网站主页；可手动输入标签，或抓取标签后点击添加。")

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        self.tag_browser = TagBrowser(self.cfg)
        self.selected = SelectedTags()
        self.browser = BrowserWidget(self.cfg)

        # 右侧上：标签浏览 / 手动输入
        right_top = QWidget()
        right_top.setObjectName("rightTop")
        rt = QVBoxLayout(right_top)
        rt.setContentsMargins(0, 0, 0, 0)
        rt.addWidget(QLabel("标签浏览 / 手动输入（点击芯片加入已选）"))
        rt.addWidget(self.tag_browser, 1)

        # 右侧中：已选标签 + 按钮 + 进度
        right_mid = QWidget()
        right_mid.setObjectName("rightMid")
        rm = QVBoxLayout(right_mid)
        rm.setContentsMargins(0, 0, 0, 0)
        rm.addWidget(QLabel("已选标签（悬停标签可点右上角 × 移除）"))
        self.selected.setMinimumHeight(70)
        rm.addWidget(self.selected, 1)

        row1 = QHBoxLayout()
        self.btn_preview = QPushButton("预览")
        self.btn_download = QPushButton("下载全部")
        self.btn_partial = QPushButton("部分下载")
        self.btn_confirm = QPushButton("确认下载所选封面")
        for btn in (self.btn_preview, self.btn_download, self.btn_partial, self.btn_confirm):
            btn.setMinimumHeight(32)
            row1.addWidget(btn)
        rm.addLayout(row1)

        row2 = QHBoxLayout()
        self.btn_clear_tags = QPushButton("清空标签")
        self.btn_clear_sel = QPushButton("清空封面选择")
        self.btn_settings = QPushButton("设置")
        self.btn_cancel = QPushButton("取消任务")
        for btn in (self.btn_clear_tags, self.btn_clear_sel, self.btn_settings, self.btn_cancel):
            row2.addWidget(btn)
        rm.addLayout(row2)

        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress_label = QLabel("空闲")
        rm.addWidget(self.progress)
        rm.addWidget(self.progress_label)

        # 右侧下：日志
        right_bottom = QWidget()
        right_bottom.setObjectName("rightBottom")
        rb = QVBoxLayout(right_bottom)
        rb.setContentsMargins(0, 0, 0, 0)
        rb.addWidget(QLabel("日志"))
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(60)
        self.log_view.setFont(QFont("Consolas", 9))
        self.log_view.setStyleSheet(
            "QPlainTextEdit { background: #1e1e1e; color: #ddd; "
            "border: 1px solid #3a3a3a; border-radius: 4px; }"
        )
        rb.addWidget(self.log_view, 1)

        self.right_splitter = QSplitter(Qt.Vertical)
        self.right_splitter.addWidget(right_top)
        self.right_splitter.addWidget(right_mid)
        self.right_splitter.addWidget(right_bottom)
        self.right_splitter.setStretchFactor(0, 5)
        self.right_splitter.setStretchFactor(1, 3)
        self.right_splitter.setStretchFactor(2, 2)
        self.right_splitter.setSizes([450, 280, 140])
        self.right_splitter.setChildrenCollapsible(False)

        self.main_splitter = QSplitter(Qt.Horizontal)
        self.main_splitter.addWidget(self.browser)
        self.main_splitter.addWidget(self.right_splitter)
        self.main_splitter.setStretchFactor(0, 3)
        self.main_splitter.setStretchFactor(1, 2)
        self.main_splitter.setSizes([800, 600])
        self.main_splitter.setChildrenCollapsible(False)

        self.setCentralWidget(self.main_splitter)
        self.setStatusBar(QStatusBar())
        # 统一所有 Qt 控件滚动条为深色，避免出现大块白底。
        self.setStyleSheet("""
            QWidget#rightTop, QWidget#rightMid, QWidget#rightBottom {
                background: #1e1e1e; }
            QLabel { color: #ddd; }
            QLineEdit, QComboBox { background: #252525; color: #ddd;
                border: 1px solid #3a3a3a; border-radius: 3px; padding: 2px 4px; }
            QPushButton { background: #2b2b2b; color: #ddd;
                border: 1px solid #4a4a4a; border-radius: 3px; padding: 4px 6px; }
            QPushButton:hover { background: #333b45; }
            QProgressBar { background: #252525; color: #ddd;
                border: 1px solid #3a3a3a; border-radius: 3px; text-align: center; }
            QProgressBar::chunk { background: #3a6ea5; }
            QSplitter::handle { background: #2b2b2b; }
            QSplitter::handle:horizontal { width: 4px; }
            QSplitter::handle:vertical { height: 4px; }
            QSplitter::handle:hover { background: #3a6ea5; }
            QStatusBar { background: #1e1e1e; color: #aaa; }
            QScrollArea { background: #1e1e1e; }
            QScrollBar:vertical { background: #1e1e1e; width: 12px; margin: 0; }
            QScrollBar::handle:vertical { background: #4a4a4a;
                border-radius: 6px; min-height: 24px; }
            QScrollBar::handle:vertical:hover { background: #6a6a6a; }
            QScrollBar:horizontal { background: #1e1e1e; height: 12px; margin: 0; }
            QScrollBar::handle:horizontal { background: #4a4a4a;
                border-radius: 6px; min-width: 24px; }
            QScrollBar::handle:horizontal:hover { background: #6a6a6a; }
            QScrollBar::add-line, QScrollBar::sub-line { background: #2b2b2b; }
            QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
        """)
        self._restore_layout()

    def _restore_layout(self) -> None:
        """按配置中的权重恢复左右占比与右侧三段高度。"""
        for splitter, key, expected in (
            (self.main_splitter, "layout_main_weights", 2),
            (self.right_splitter, "layout_right_weights", 3),
        ):
            raw = self.cfg.get(key)
            if not isinstance(raw, list) or len(raw) != expected:
                continue
            try:
                weights = [max(0.02, float(x)) for x in raw]
            except (TypeError, ValueError):
                continue
            total = sum(weights)
            if total <= 0:
                continue
            available = sum(splitter.sizes())
            if available <= 0:
                continue
            splitter.setSizes(
                [max(40, int(available * w / total)) for w in weights]
            )

    def closeEvent(self, event) -> None:
        """保存用户手动调整的区域比例。"""
        for splitter, key in (
            (self.main_splitter, "layout_main_weights"),
            (self.right_splitter, "layout_right_weights"),
        ):
            sizes = splitter.sizes()
            total = sum(sizes) or 1
            self.cfg[key] = [round(x / total, 4) for x in sizes]
        config.save(self.cfg)
        super().closeEvent(event)

    def _connect(self) -> None:
        self.tag_browser.load_requested.connect(self.on_load_tags)
        self.tag_browser.tag_clicked.connect(self.on_tag_clicked)
        self.tag_browser.manual_tags_entered.connect(self.on_manual_tags)
        self.btn_preview.clicked.connect(self.on_preview)
        self.btn_download.clicked.connect(self.on_download_all)
        self.btn_partial.clicked.connect(self.on_partial)
        self.btn_confirm.clicked.connect(self.on_confirm_partial)
        self.btn_clear_tags.clicked.connect(self.selected.clear)
        self.btn_clear_sel.clicked.connect(self.browser.clear_selection)
        self.btn_settings.clicked.connect(self.on_settings)
        self.btn_cancel.clicked.connect(self.on_cancel)
        self.browser.selectionChanged.connect(
            lambda n: self._log(f"内置浏览器已标记 {n} 张封面")
        )

    # ---------------- 工具 ----------------
    def _log(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def _tag_string(self) -> str:
        tags = list(self.selected.names())
        rating = self.cfg.get("rating", "any")
        if rating != "any":
            tags.append(f"rating:{rating}")
        return " ".join(tags)

    def _require_tags(self) -> bool:
        if self.selected.count() == 0:
            QMessageBox.information(self, "提示", "请先添加标签（可手动输入或抓取后点击）。")
            return False
        return True

    def _start_worker(self, kind: str, payload=None) -> None:
        if self._worker and self._worker.isRunning():
            QMessageBox.information(self, "提示", "已有任务运行中，请先取消或等待完成。")
            return
        self._worker = Worker(self.cfg, kind, payload)
        self._worker.progress.connect(self._on_progress)
        self._worker.batch.connect(self._on_batch)
        self._worker.recorded.connect(self._on_recorded)
        self._worker.done.connect(self._on_done)
        self._worker.error.connect(self._on_error)
        self._worker.finished.connect(self._on_finished)
        self._worker.start()

    def _on_batch(self, tags: list) -> None:
        self.tag_browser.append_tags(tags)
        self._log(f"新增 {len(tags)} 个标签，共 {len(self.tag_browser._tags):,} 个")

    def _on_progress(self, done: int, total: int, text: str) -> None:
        self.progress_label.setText(text)
        if total > 0:
            self.progress.setMaximum(total)
            self.progress.setValue(min(done, total))
        else:
            self.progress.setMaximum(0)
            self.progress.setValue(done)

    def _on_finished(self) -> None:
        # 保留已结束的线程对象，避免在 run() 返回前被 Python GC 回收。
        sender = self.sender()
        if sender is not None:
            self._old_workers.append(sender)
            while len(self._old_workers) > 5:
                self._old_workers.pop(0).deleteLater()
        self.progress.setMaximum(100)
        self.progress.setValue(100 if self.progress.value() > 0 else 0)

    def _on_error(self, message: str) -> None:
        self._log(f"错误：{message}")
        QMessageBox.warning(self, "错误", message)

    # ---------------- 动作 ----------------
    def on_load_tags(self) -> None:
        self.tag_browser.load_btn.setEnabled(False)
        self.tag_browser.set_tags([])
        self.tag_browser.set_status("抓取中…")
        self._start_worker("tags")

    def on_tag_clicked(self, name: str, count: int) -> None:
        if self.selected.add(name, count):
            self._log(f"添加标签：{name}")
        else:
            self._log(f"标签已存在：{name}")

    def on_manual_tags(self, text: str) -> None:
        """手动输入任意标签，无需抓取、无需真实存在。"""
        added = []
        for name in re.split(r"[\s,，]+", text.strip()):
            if name and self.selected.add(name):
                added.append(name)
        self._log(f"手动添加 {len(added)} 个标签：{', '.join(added) if added else '无新增'}")

    def on_preview(self) -> None:
        if not self._require_tags():
            return
        self.browser.show_tag_page(list(self.selected.names()) + (
            [] if self.cfg.get("rating") == "any" else [f"rating:{self.cfg['rating']}"]
        ))
        self._log("预览：内置浏览器已打开筛选页面")

    def on_download_all(self) -> None:
        if not self._require_tags():
            return
        self._post_action = "download"
        self._current_is_partial = False
        self._current_name_prefix = " ".join(self.selected.names())
        self._current_tag_string = self._tag_string()
        self._start_worker("posts", self._current_tag_string)
        self._log("正在枚举筛选结果，请稍候…")

    def on_partial(self) -> None:
        if not self._require_tags():
            return
        self.browser.start_partial(list(self.selected.names()) + (
            [] if self.cfg.get("rating") == "any" else [f"rating:{self.cfg['rating']}"]
        ))
        self._log("部分下载：点击封面只会标记，不会跳转。完成后点「确认下载所选封面」。")

    def on_confirm_partial(self) -> None:
        def handle(ids):
            if not ids:
                QMessageBox.information(self, "提示", "尚未标记任何封面。")
                return
            self._post_action = "download"
            self._current_is_partial = True
            self._current_name_prefix = " ".join(self.selected.names())
            self._current_tag_string = self._tag_string()
            self._start_worker("partial_posts", ids)
            self._log(f"已记录 {len(ids)} 个链接，正在解析原图地址…")
        self.browser.get_selected_ids(handle)

    def on_settings(self) -> None:
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec():
            self.cfg = dlg.values()
            config.save(self.cfg)
            self.tag_browser.update_settings(self.cfg)
            from PySide6.QtWebEngineCore import QWebEngineProfile
            QWebEngineProfile.defaultProfile().setHttpUserAgent(
                self.cfg["user_agent"]
            )
            self._log("设置已保存。")

    def on_cancel(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel_current()
            self._log("已发送取消信号。")

    # ---------------- 下载记录 / 队列 ----------------
    def _split_duplicates(self, posts: list):
        normal, dups = [], []
        for post in posts:
            entry = self.history.get(str(post.id))
            if history.file_exists(entry):
                dups.append((post, entry))
            else:
                normal.append(post)
        return normal, dups

    def _enqueue_download(self, posts: list, directory: str, prefix: str) -> None:
        if not posts:
            return
        self._download_queue.append((posts, directory, prefix))
        self._pump_downloads()

    def _pump_downloads(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        if not self._download_queue:
            return
        posts, directory, prefix = self._download_queue.pop(0)
        self._start_worker("download", (posts, directory, prefix))

    def _show_duplicates(self, pairs: list) -> None:
        if self._dup_dialog is None:
            self._dup_dialog = DuplicateDialog(self)
            self._dup_dialog.decided.connect(self._on_dup_decided)
        self._dup_dialog.add_items(pairs)
        self._log(
            f"发现 {len(pairs)} 个重复文件，已列出等待确认；"
            "其他下载不受影响。"
        )

    def _on_dup_decided(self, decisions: list) -> None:
        approved = [post for post, ok in decisions if ok]
        self._log(
            f"重复文件处理：同意 {len(approved)}，"
            f"拒绝 {len(decisions) - len(approved)}"
        )
        if approved:
            directory = self.cfg.get("download_dir") or str(
                Path.cwd() / "downloads"
            )
            self._enqueue_download(approved, directory, self._current_name_prefix)

    def _on_recorded(self, item: tuple) -> None:
        post_id, url, path = item
        self.history[str(post_id)] = {"url": url, "path": path}
        history.save(self.history)

    # ---------------- 回调 ----------------
    def _on_done(self, result: tuple) -> None:
        # done 由 run() 发出，此时线程尚未结束；先释放占用以便链式启动下载。
        self._worker = None
        kind, data = result
        if kind == "tags":
            self.tag_browser.set_tags(data)
            self.tag_browser.load_btn.setEnabled(True)
            self._log(f"标签抓取完成：{len(data):,} 个")

        elif kind == "posts":
            self._posts_cache = data
            self._log(f"筛选结果：{len(data):,} 个帖子")
            if not data:
                QMessageBox.information(self, "提示", "没有匹配的内容。")
                return
            if self._post_action == "download":
                if not self._current_is_partial:
                    limit = int(self.cfg.get("batch_download_limit", 0) or 0)
                    if limit > 0 and len(data) > limit:
                        self._log(
                            f"批量下载上限 {limit}，仅取前 {limit} 个；"
                            "部分下载不受此限制。"
                        )
                        data = data[:limit]
                directory = self.cfg.get("download_dir") or str(
                    Path.cwd() / "downloads"
                )
                normal, dups = self._split_duplicates(data)
                if dups:
                    self._show_duplicates(dups)
                if normal:
                    self._enqueue_download(
                        normal, directory, self._current_name_prefix
                    )

        elif kind == "download":
            self._log(
                f"下载完成：成功 {data['ok']}，失败 {data['fail']}，"
                f"跳过 {data['skip']}。"
            )
            self._pump_downloads()
            QMessageBox.information(
                self, "完成",
                f"成功 {data['ok']}｜失败 {data['fail']}｜跳过 {data['skip']}\n"
                f"目录：{self.cfg.get('download_dir')}",
            )
