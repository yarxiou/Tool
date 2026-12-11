"""标签浏览、排序与已选标签芯片区域。

抓取标签区使用虚拟化绘制：内存保存全部标签，按视口宽度装箱成行，
滚动条反映真实总高度，屏幕上只绘制可视行，避免创建上万个 QWidget。
"""
import time

from PySide6.QtCore import (
    Qt, QRect, QPoint, QSize, QRectF, Signal, QStringListModel, QTimer,
)
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import (
    QAbstractScrollArea, QComboBox, QCompleter, QFrame, QHBoxLayout, QLabel,
    QLayout, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from core.models import Tag


class FlowLayout(QLayout):
    """自动换行的芯片布局（仅用于数量很少的已选标签）。"""

    def __init__(self, parent=None, margin=2, spacing=5):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(margin, margin, margin, margin)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)
        self.invalidate()

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            item = self._items.pop(index)
            self.invalidate()
            return item
        return None

    def invalidate(self):
        for item in self._items:
            if hasattr(item, "_flow_hint"):
                del item._flow_hint
            if hasattr(item, "_flow_min"):
                del item._flow_min
        super().invalidate()

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            mini = getattr(item, "_flow_min", None)
            if mini is None:
                mini = item.minimumSize()
                item._flow_min = mini
            size = size.expandedTo(mini)
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    @staticmethod
    def _hint(item):
        hint = getattr(item, "_flow_hint", None)
        if hint is None:
            hint = item.sizeHint()
            item._flow_hint = hint
        return hint

    def _do_layout(self, rect, test_only):
        x, y = rect.x(), rect.y()
        line_height = 0
        spacing = self.spacing()
        for item in self._items:
            hint = self._hint(item)
            w, h = hint.width(), hint.height()
            if x + w > rect.right() and x > rect.x():
                x = rect.x()
                y += line_height + spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += w + spacing
            line_height = max(line_height, h)
        return y + line_height - rect.y() + self.contentsMargins().bottom()


class TagChip(QFrame):
    """单个已选标签；鼠标悬停时右上角出现取消按钮。"""

    removed = Signal(str)

    def __init__(self, name: str, count: int | None = None):
        super().__init__()
        self.name = name
        self.setMouseTracking(True)
        self.setObjectName("tagChip")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 4, 2)
        layout.setSpacing(4)

        text = name if count is None else f"{name}  ({count:,})"
        self.label = QLabel(text)
        self.label.setObjectName("tagChipLabel")
        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("tagChipClose")
        self.close_btn.setFixedSize(16, 16)
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.setVisible(False)
        self.close_btn.clicked.connect(lambda: self.removed.emit(self.name))

        layout.addWidget(self.label)
        layout.addWidget(self.close_btn)
        # 样式由父容器统一提供，避免每个芯片单独编译 stylesheet。

    def enterEvent(self, event):
        self.close_btn.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.close_btn.setVisible(False)
        super().leaveEvent(event)


class SelectedTags(QWidget):
    """已选标签容器。"""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._chips: dict[str, TagChip] = {}
        self._container = QWidget()
        self._container.setObjectName("tagFlowHost")
        self._flow = FlowLayout(self._container)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(self._container)
        self._scroll.setObjectName("selectedScroll")
        self.setStyleSheet("""
            QScrollArea#selectedScroll { border: 1px solid #3a3a3a;
                border-radius: 4px; background: #222; }
            QWidget#tagFlowHost { background: #222; }
            QFrame#tagChip { border: 1px solid #4a4a4a; border-radius: 11px;
                             background: #2b2b2b; }
            QFrame#tagChip:hover { border: 1px solid #6a9fd8; background: #333b45; }
            QLabel#tagChipLabel { color: #e0e0e0; padding-right: 2px; }
            QPushButton#tagChipClose { background: #c0392b; color: white;
                border: none; border-radius: 8px; font-size: 13px; padding: 0px; }
            QPushButton#tagChipClose:hover { background: #e74c3c; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._scroll)

    def add(self, name: str, count: int | None = None) -> bool:
        if not name or name in self._chips:
            return False
        chip = TagChip(name, count)
        chip.removed.connect(self.remove)
        self._chips[name] = chip
        self._flow.addWidget(chip)
        self.changed.emit()
        return True

    def remove(self, name: str) -> None:
        chip = self._chips.pop(name, None)
        if chip:
            self._flow.removeWidget(chip)
            chip.deleteLater()
            self.changed.emit()

    def clear(self) -> None:
        for name in list(self._chips):
            self.remove(name)

    def names(self) -> list[str]:
        return list(self._chips)

    def count(self) -> int:
        return len(self._chips)


class VirtualTagView(QAbstractScrollArea):
    """虚拟化标签芯片视图：真实滚动条 + 只绘制可视行。"""

    chipClicked = Signal(object)

    ROW_H = 24.0
    GAP = 5.0
    MARGIN = 6.0
    H_PADDING = 16.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("tagVirtualView")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setMouseTracking(True)
        viewport = QWidget(self)
        viewport.setObjectName("tagViewport")
        viewport.setMouseTracking(True)
        self.setViewport(viewport)
        self.setStyleSheet("""
            QWidget#tagViewport { background: #1e1e1e; }
            QAbstractScrollArea#tagVirtualView { border: 1px solid #3a3a3a;
                border-radius: 4px; background: #1e1e1e; }
        """)

        self._tags: list[Tag] = []
        self._rows: list[tuple] = []
        self._content_height = 0
        self._hovered: Tag | None = None
        self._last_scroll = 0.0
        self._last_value = 0

        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.timeout.connect(self.relayout)
        self._paint_timer = QTimer(self)
        self._paint_timer.setSingleShot(True)
        self._paint_timer.setInterval(16)
        self._paint_timer.timeout.connect(self._repaint)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)

    def sizeHint(self) -> QSize:
        return QSize(260, 160)

    # ---------- 数据 ----------
    def set_tags(self, tags: list[Tag]) -> None:
        self._relayout_timer.stop()
        self._tags = list(tags)
        self.verticalScrollBar().setValue(0)
        self.relayout()

    def append_tags(self, tags: list[Tag]) -> None:
        self._tags.extend(tags)
        # 抓取期间合并重排，避免每批都测量上万个标签。
        self._relayout_timer.start(250)

    def relayout(self) -> None:
        """按当前视口宽度装箱成行，并同步真实滚动条范围。"""
        self._relayout_timer.stop()
        width = max(80.0, float(self.viewport().width()) - 2 * self.MARGIN)
        fm = QFontMetricsF(self.font())
        rows: list[tuple] = []
        current: list[tuple] = []
        row_y = self.MARGIN
        x = self.MARGIN
        for tag in self._tags:
            text = f"{tag.name}  ({tag.count:,})"
            available = width - self.H_PADDING
            text_w = fm.horizontalAdvance(text)
            if text_w > available:
                text = fm.elidedText(text, Qt.ElideRight, available)
                text_w = fm.horizontalAdvance(text)
            w = text_w + self.H_PADDING
            if current and x + w > width - self.MARGIN:
                rows.append((row_y, self.ROW_H, current))
                row_y += self.ROW_H + self.GAP
                current = []
                x = self.MARGIN
            current.append((x, w, text, tag))
            x += w + self.GAP
        if current:
            rows.append((row_y, self.ROW_H, current))

        self._rows = rows
        self._content_height = row_y + self.ROW_H + self.MARGIN
        sb = self.verticalScrollBar()
        sb.setRange(0, max(0, int(self._content_height - self.viewport().height())))
        sb.setPageStep(max(1, self.viewport().height()))
        self._repaint()

    # ---------- 滚动 ----------
    def _on_scroll(self, value: int) -> None:
        now = time.monotonic()
        jump = abs(value - self._last_value)
        slow = now - self._last_scroll >= 0.016
        big_jump = jump > max(80, self.viewport().height() // 2)
        # 慢滚或大幅跳转立即更新；快滚合并到下一帧。
        if slow or big_jump:
            self._paint_timer.stop()
            self._repaint()
        else:
            self._paint_timer.start()
        self._last_scroll = now
        self._last_value = value

    def _repaint(self) -> None:
        self.viewport().update()

    # ---------- 绘制与交互 ----------
    def paintEvent(self, event) -> None:
        painter = QPainter(self.viewport())
        painter.fillRect(self.viewport().rect(), QColor("#1e1e1e"))
        painter.setRenderHint(QPainter.Antialiasing)

        offset = self.verticalScrollBar().value()
        view_h = self.viewport().height()
        for y, row_h, chips in self._rows:
            sy = y - offset
            if sy + row_h < 0:
                continue
            if sy > view_h:
                break
            for x, w, text, tag in chips:
                chip_rect = QRectF(x, sy, w, row_h)
                hovered = tag is self._hovered
                painter.setBrush(QColor("#33465d" if hovered else "#252e38"))
                painter.setPen(QColor("#6a9fd8" if hovered else "#3f4b58"))
                painter.drawRoundedRect(chip_rect, row_h / 2, row_h / 2)
                painter.setPen(QColor("#d6e3f2"))
                painter.drawText(chip_rect, Qt.AlignCenter, text)
        painter.end()

    def _chip_at(self, pos):
        offset = self.verticalScrollBar().value()
        py = pos.y()
        for y, row_h, chips in self._rows:
            sy = y - offset
            if py < sy or py > sy + row_h:
                continue
            for x, w, _text, tag in chips:
                if x <= pos.x() <= x + w:
                    return tag
        return None

    def mouseMoveEvent(self, event) -> None:
        tag = self._chip_at(event.position())
        if tag is not self._hovered:
            self._hovered = tag
            self.viewport().setCursor(
                Qt.PointingHandCursor if tag else Qt.ArrowCursor
            )
            self._repaint()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        tag = self._chip_at(event.position())
        if tag is not None:
            self.chipClicked.emit(tag)
        super().mousePressEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hovered is not None:
            self._hovered = None
            self.viewport().setCursor(Qt.ArrowCursor)
            self._repaint()
        super().leaveEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout_timer.start(0)


class TagBrowser(QWidget):
    """标签浏览区：搜索、排序、正逆序、芯片点击添加、手动输入联想。"""
    tag_clicked = Signal(str, int)
    load_requested = Signal()
    manual_tags_entered = Signal(str)

    def __init__(self, cfg: dict | None = None):
        super().__init__()
        self.cfg = dict(cfg or {})
        self._tags: list[Tag] = []
        self._completer: QCompleter | None = None
        self._completer_model = QStringListModel(self)
        self._completer_timer = QTimer(self)
        self._completer_timer.setSingleShot(True)
        self._completer_timer.setInterval(600)
        self._completer_timer.timeout.connect(self._apply_completer)
        self._batch_refresh_timer = QTimer(self)
        self._batch_refresh_timer.setSingleShot(True)
        self._batch_refresh_timer.setInterval(400)
        self._batch_refresh_timer.timeout.connect(self._refresh)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索标签名…")
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._refresh)
        self.search.textChanged.connect(lambda: self._search_timer.start())

        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["按数量", "按字母"])
        self.sort_combo.currentIndexChanged.connect(self._refresh)

        self.order_combo = QComboBox()
        self.order_combo.addItems(["降序", "升序"])
        self.order_combo.currentIndexChanged.connect(self._refresh)

        controls = QHBoxLayout()
        controls.addWidget(self.search, 1)
        controls.addWidget(self.sort_combo)
        controls.addWidget(self.order_combo)

        self.load_btn = QPushButton("抓取全部标签")
        self.load_btn.clicked.connect(lambda: self.load_requested.emit())
        self.count_label = QLabel("未加载")
        top = QHBoxLayout()
        top.addWidget(self.load_btn)
        top.addWidget(self.count_label, 1)

        self.manual_input = QLineEdit()
        self.manual_input.setPlaceholderText(
            "手动输入标签（空格/逗号分隔，可联想已抓取标签）"
        )
        self.manual_add = QPushButton("添加")
        self.manual_add.clicked.connect(self._emit_manual)
        self.manual_input.returnPressed.connect(self._emit_manual)
        manual_row = QHBoxLayout()
        manual_row.addWidget(self.manual_input, 1)
        manual_row.addWidget(self.manual_add)

        self.view = VirtualTagView(self)
        self.view.chipClicked.connect(self._on_chip_clicked)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(controls)
        layout.addLayout(top)
        layout.addLayout(manual_row)
        layout.addWidget(self.view, 1)

        self._update_completer(immediate=True)

    # ---------- 手动输入联想 ----------
    def _apply_completer(self) -> None:
        if self._completer is not None:
            self._completer_model.setStringList([t.name for t in self._tags])

    def _update_completer(self, immediate: bool = False) -> None:
        if not self.cfg.get("quick_search", True):
            self._completer_timer.stop()
            if self._completer is not None:
                self.manual_input.setCompleter(None)
                self._completer = None
            return
        if self._completer is None:
            self._completer = QCompleter(self)
            self._completer.setCompletionMode(QCompleter.PopupCompletion)
            self._completer.setCaseSensitivity(Qt.CaseInsensitive)
            self._completer.setModel(self._completer_model)
            self.manual_input.setCompleter(self._completer)
        self._completer.setMaxVisibleItems(
            max(3, min(50, int(self.cfg.get("quick_search_limit", 10))))
        )
        if immediate:
            self._completer_timer.stop()
            self._apply_completer()
        else:
            self._completer_timer.start()

    def update_settings(self, cfg: dict) -> None:
        self.cfg = dict(cfg)
        self._update_completer(immediate=True)

    def _emit_manual(self) -> None:
        text = self.manual_input.text().strip()
        if not text:
            return
        self.manual_tags_entered.emit(text)
        self.manual_input.clear()

    # ---------- 数据刷新 ----------
    def set_tags(self, tags: list[Tag]) -> None:
        self._batch_refresh_timer.stop()
        self._tags = list(tags)
        self._update_completer(immediate=True)
        self._refresh()

    def append_tags(self, tags: list[Tag]) -> None:
        """增量追加一批标签；默认排序下直接交给视图合并重排。"""
        self._tags.extend(tags)
        self._update_completer()
        if (
            not self.search.text().strip()
            and self.sort_combo.currentIndex() == 0
            and self.order_combo.currentIndex() == 0
        ):
            # 默认排序：直接交给视图追加并合并重排，不重置用户滚动位置。
            self.view.append_tags(tags)
        else:
            self._batch_refresh_timer.start()
        self.count_label.setText(f"抓取中… 共 {len(self._tags):,} 个标签")

    def set_status(self, text: str) -> None:
        self.count_label.setText(text)

    def _refresh(self, *_) -> None:
        keyword = self.search.text().strip().lower()
        by_name = self.sort_combo.currentIndex() == 1
        descending = self.order_combo.currentIndex() == 0

        filtered = [t for t in self._tags if keyword in t.name.lower()]
        if by_name:
            filtered.sort(key=lambda t: t.name.lower(), reverse=descending)
        else:
            filtered.sort(key=lambda t: (t.count, t.name.lower()), reverse=descending)

        self.view.set_tags(filtered)
        self.count_label.setText(f"{len(filtered):,} / {len(self._tags):,} 个标签")

    def _on_chip_clicked(self, tag: Tag) -> None:
        self.tag_clicked.emit(tag.name, tag.count)
