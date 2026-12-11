"""设置对话框。"""
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSpinBox, QVBoxLayout,
)


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(460)
        self.cfg = dict(cfg)

        self.ua = QLineEdit(self.cfg.get("user_agent", ""))
        self.dir_edit = QLineEdit(self.cfg.get("download_dir", ""))
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._pick_dir)
        dir_row = QHBoxLayout()
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(browse)

        self.req_delay = QDoubleSpinBox()
        self.req_delay.setRange(0.0, 30.0)
        self.req_delay.setSingleStep(0.1)
        self.req_delay.setDecimals(2)
        self.req_delay.setValue(float(self.cfg.get("request_delay", 1.0)))

        self.dl_delay = QDoubleSpinBox()
        self.dl_delay.setRange(0.0, 30.0)
        self.dl_delay.setSingleStep(0.1)
        self.dl_delay.setDecimals(2)
        self.dl_delay.setValue(float(self.cfg.get("download_delay", 0.3)))

        self.concurrent = QSpinBox()
        self.concurrent.setRange(1, 16)
        self.concurrent.setValue(int(self.cfg.get("max_concurrent", 3)))

        self.max_tags = QSpinBox()
        self.max_tags.setRange(100, 500000)
        self.max_tags.setSingleStep(1000)
        self.max_tags.setValue(int(self.cfg.get("max_tags", 20000)))

        self.tag_page = QSpinBox()
        self.tag_page.setRange(1, 320)
        self.tag_page.setValue(int(self.cfg.get("tag_page_size", 320)))

        self.post_page = QSpinBox()
        self.post_page.setRange(1, 320)
        self.post_page.setValue(int(self.cfg.get("post_page_size", 320)))

        self.rating = QComboBox()
        self.rating.addItems(["any", "safe", "questionable", "explicit"])
        idx = self.rating.findText(self.cfg.get("rating", "any"))
        self.rating.setCurrentIndex(max(0, idx))

        self.retry_count = QSpinBox()
        self.retry_count.setRange(1, 10)
        self.retry_count.setValue(int(self.cfg.get("retry_count", 4)))

        self.retry_backoff = QDoubleSpinBox()
        self.retry_backoff.setRange(0.0, 30.0)
        self.retry_backoff.setSingleStep(0.5)
        self.retry_backoff.setDecimals(1)
        self.retry_backoff.setValue(float(self.cfg.get("retry_backoff", 1.0)))

        self.proxy = QLineEdit(self.cfg.get("proxy", ""))
        self.proxy.setPlaceholderText("留空=系统代理；none=禁用；或 http://host:port")

        self.tag_interval = QDoubleSpinBox()
        self.tag_interval.setRange(0.0, 60.0)
        self.tag_interval.setSingleStep(0.5)
        self.tag_interval.setDecimals(1)
        self.tag_interval.setValue(float(self.cfg.get("tag_refresh_interval", 2.0)))

        self.batch_limit = QSpinBox()
        self.batch_limit.setRange(0, 100000)
        self.batch_limit.setSpecialValueText("不限")
        self.batch_limit.setSingleStep(100)
        self.batch_limit.setValue(int(self.cfg.get("batch_download_limit", 0)))

        self.quick_search = QCheckBox("启用（按已抓取标签联想）")
        self.quick_search.setChecked(bool(self.cfg.get("quick_search", True)))

        self.quick_limit = QSpinBox()
        self.quick_limit.setRange(3, 50)
        self.quick_limit.setValue(int(self.cfg.get("quick_search_limit", 10)))

        self.naming = QLineEdit(self.cfg.get("naming_template", "{tags}_{index}.{ext}"))
        self.naming.setPlaceholderText("{tags}_{index}.{ext}")
        naming_hint = QLabel(
            "可用变量：{tags} 标签组合、{index} 序号、{id} 帖子ID、"
            "{ext} 扩展名、{rating} 评分"
        )
        naming_hint.setWordWrap(True)
        naming_hint.setStyleSheet("color: #888; font-size: 11px;")

        form = QFormLayout()
        form.addRow(QLabel("User-Agent（e621 要求）"), self.ua)
        form.addRow(QLabel("下载目录"), dir_row)
        form.addRow(QLabel("API 请求间隔（秒）"), self.req_delay)
        form.addRow(QLabel("文件下载间隔（秒）"), self.dl_delay)
        form.addRow(QLabel("最大并发下载数"), self.concurrent)
        form.addRow(QLabel("最多抓取标签数"), self.max_tags)
        form.addRow(QLabel("标签分页大小"), self.tag_page)
        form.addRow(QLabel("帖子分页大小"), self.post_page)
        form.addRow(QLabel("评分过滤"), self.rating)
        form.addRow(QLabel("网络失败重试次数"), self.retry_count)
        form.addRow(QLabel("重试退避基数（秒）"), self.retry_backoff)
        form.addRow(QLabel("代理"), self.proxy)
        form.addRow(QLabel("标签刷新间隔（秒）"), self.tag_interval)
        form.addRow(QLabel("批量下载数量上限"), self.batch_limit)
        form.addRow(QLabel("快速搜索联想"), self.quick_search)
        form.addRow(QLabel("联想结果条数"), self.quick_limit)
        form.addRow(QLabel("文件命名模板"), self.naming)
        form.addRow(naming_hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _pick_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择下载目录", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)

    def values(self) -> dict:
        result = dict(self.cfg)
        result.update({
            "user_agent": self.ua.text().strip() or self.cfg["user_agent"],
            "download_dir": self.dir_edit.text().strip() or self.cfg["download_dir"],
            "request_delay": self.req_delay.value(),
            "download_delay": self.dl_delay.value(),
            "max_concurrent": self.concurrent.value(),
            "max_tags": self.max_tags.value(),
            "tag_page_size": self.tag_page.value(),
            "post_page_size": self.post_page.value(),
            "rating": self.rating.currentText(),
            "retry_count": self.retry_count.value(),
            "retry_backoff": self.retry_backoff.value(),
            "proxy": self.proxy.text().strip(),
            "tag_refresh_interval": self.tag_interval.value(),
            "batch_download_limit": self.batch_limit.value(),
            "quick_search": self.quick_search.isChecked(),
            "quick_search_limit": self.quick_limit.value(),
            "naming_template": self.naming.text().strip() or "{tags}_{index}.{ext}",
        })
        return result
