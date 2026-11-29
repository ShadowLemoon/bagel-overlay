from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QWidget
from qfluentwidgets import BodyLabel

from ..duke_data import KIND_STYLES, KindStyle
from ..markers import draw_marker

ICON_SIZE: int = 30
"""图例图标的边长（逻辑像素）。"""

ICON_SCALE: float = 1.5
"""图例里标记相对局内的放大倍数，方便看清形状。"""

COLUMNS: int = 3


def render_icon(style: KindStyle, device_ratio: float, dashed: bool = False) -> QPixmap:
    """把一类点位的标记画在深色底上，底色模拟游戏小地图，浅色深色主题下都清楚。"""
    pixmap = QPixmap(round(ICON_SIZE * device_ratio), round(ICON_SIZE * device_ratio))
    pixmap.setDevicePixelRatio(device_ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(38, 46, 58))
    painter.drawRoundedRect(QRectF(0, 0, ICON_SIZE, ICON_SIZE), 6, 6)
    painter.translate(ICON_SIZE / 2.0, ICON_SIZE / 2.0)
    painter.scale(ICON_SCALE, ICON_SCALE)
    draw_marker(painter, style.shape, style.color, QPointF(0, 0), dashed=dashed)
    painter.end()
    return pixmap


class LegendPanel(QWidget):
    """点位图例：每类点位画出局内实际使用的形状和颜色，另有实线、虚线边框的含义。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Args:
            parent: Qt 父对象。
        """
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(4, 4, 4, 4)
        self._grid.setHorizontalSpacing(24)
        self._grid.setVerticalSpacing(10)
        ratio = self.devicePixelRatioF()

        index = 0
        for style in KIND_STYLES.values():
            self._add_cell(index, render_icon(style, ratio), style.label)
            index += 1
        # 跳到下一行开头，用同一个形状对比两种边框
        index = -(-index // COLUMNS) * COLUMNS
        sample = KIND_STYLES['electronic']
        self._add_cell(index, render_icon(sample, ratio), '实线边框：固定刷新')
        self._add_cell(index + 1, render_icon(sample, ratio, dashed=True), '虚线边框：概率刷新')
        for column in range(COLUMNS):
            self._grid.setColumnStretch(column, 1)

    def _add_cell(self, index: int, pixmap: QPixmap, text: str) -> None:
        """在第 index 格放一个图标加说明文字，按行优先排列。"""
        icon = QLabel(self)
        icon.setPixmap(pixmap)
        icon.setFixedSize(ICON_SIZE, ICON_SIZE)
        cell = QHBoxLayout()
        cell.setSpacing(10)
        cell.addWidget(icon)
        cell.addWidget(BodyLabel(text, self), 1)
        self._grid.addLayout(cell, index // COLUMNS, index % COLUMNS)
