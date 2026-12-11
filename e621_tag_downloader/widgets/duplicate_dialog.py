"""重复下载确认窗口（非模态，可追加条目，支持全同意/全拒绝/逐项）。"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton,
    QVBoxLayout,
)


class DuplicateDialog(QDialog):
    decided = Signal(list)  # [(post, approved), ...]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("重复下载确认")
        self.setModal(False)
        self.resize(720, 360)

        self.list = QListWidget()
        self.list.setStyleSheet("""
            QListWidget { background:#1e1e1e; color:#ddd; border:1px solid #3a3a3a; }
            QListWidget::item { padding:5px; }
        """)

        row = QHBoxLayout()
        self.btn_approve = QPushButton("同意选中")
        self.btn_reject = QPushButton("拒绝选中")
        self.btn_all = QPushButton("全部同意")
        self.btn_none = QPushButton("全部拒绝")
        row.addWidget(self.btn_approve)
        row.addWidget(self.btn_reject)
        row.addWidget(self.btn_all)
        row.addWidget(self.btn_none)
        self.btn_approve.clicked.connect(lambda: self._finish("approve_checked"))
        self.btn_reject.clicked.connect(lambda: self._finish("reject_checked"))
        self.btn_all.clicked.connect(lambda: self._finish("all_approve"))
        self.btn_none.clicked.connect(lambda: self._finish("all_reject"))

        layout = QVBoxLayout(self)
        layout.addWidget(self.list)
        layout.addLayout(row)

    def add_items(self, pairs: list) -> None:
        """pairs: [(post, entry), ...]"""
        for post, entry in pairs:
            text = f"ID {post.id} | 已存路径：{entry.get('path', '')} | {post.file_url}"
            item = QListWidgetItem(text)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            item.setData(Qt.UserRole, post)
            self.list.addItem(item)
        if pairs:
            self.raise_()
            self.activateWindow()

    def has_items(self) -> bool:
        return self.list.count() > 0

    def _finish(self, mode: str) -> None:
        decisions = []
        i = 0
        while i < self.list.count():
            item = self.list.item(i)
            checked = item.checkState() == Qt.Checked
            if (
                mode == "all_approve"
                or mode == "all_reject"
                or (mode in ("approve_checked", "reject_checked") and checked)
            ):
                approved = mode in ("all_approve", "approve_checked")
                decisions.append((item.data(Qt.UserRole), approved))
                self.list.takeItem(i)
            else:
                i += 1
        if decisions:
            self.decided.emit(decisions)
