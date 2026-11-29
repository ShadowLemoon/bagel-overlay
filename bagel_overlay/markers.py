"""点位标记的形状绘制：雷达浮层和设置页图例共用同一套，保证图例和局内一致。

小地图上点很小，只靠颜色很难分清，所以每类点位同时有独立的形状和颜色：
形状是主要区分手段，颜色相近时看形状；外圈白边加黑色描边，保证在任何底色上都看得清。
白边是实线表示固定刷新，虚线表示概率刷新。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF

MARKER_RADIUS: float = 5.5
"""标记的基准半径（1080p 像素）；各形状按它换算，视觉面积大致相同。"""

DASH_PATTERN: list[float] = [1.4, 1.2]
"""虚线白边的「线段、空隙」长度，单位是白边的线宽。"""


def _polygon(vertices: list[tuple[float, float]]) -> QPainterPath:
    """顶点列表 → 闭合多边形路径。"""
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in vertices]))
    path.closeSubpath()
    return path


def _regular(sides: int, radius: float, start_degree: float) -> list[tuple[float, float]]:
    """正多边形顶点，起点角度按屏幕坐标（y 向下）顺时针算。"""
    return [
        (
            radius * math.cos(math.radians(start_degree + 360.0 * i / sides)),
            radius * math.sin(math.radians(start_degree + 360.0 * i / sides)),
        )
        for i in range(sides)
    ]


def _plus(arm: float, half_width: float, rotate_degree: float) -> list[tuple[float, float]]:
    """加号（旋转 45° 即叉号）的 12 个顶点。"""
    a, w = arm, half_width
    base = [
        (-w, -a), (w, -a), (w, -w), (a, -w), (a, w), (w, w),
        (w, a), (-w, a), (-w, w), (-a, w), (-a, -w), (-w, -w),
    ]
    cos_r = math.cos(math.radians(rotate_degree))
    sin_r = math.sin(math.radians(rotate_degree))
    return [(x * cos_r - y * sin_r, x * sin_r + y * cos_r) for x, y in base]


def marker_path(shape: str, radius: float = MARKER_RADIUS) -> QPainterPath:
    """以原点为中心的形状路径。

    Args:
        shape: 形状名：diamond、square、triangle、circle、cross、ring、hexagon、star、x。
        radius: 基准半径。

    Raises:
        ValueError: 形状名不认识。
    """
    path = QPainterPath()
    if shape == 'circle':
        path.addEllipse(QPointF(0, 0), radius, radius)
    elif shape == 'ring':
        path.addEllipse(QPointF(0, 0), radius, radius)
        path.addEllipse(QPointF(0, 0), radius * 0.4, radius * 0.4)
    elif shape == 'square':
        half = radius * 0.85
        return _polygon([(-half, -half), (half, -half), (half, half), (-half, half)])
    elif shape == 'diamond':
        vertex = radius * 1.3
        return _polygon([(0, -vertex), (vertex, 0), (0, vertex), (-vertex, 0)])
    elif shape == 'triangle':
        return _polygon(_regular(3, radius * 1.5, -90.0))
    elif shape == 'hexagon':
        return _polygon(_regular(6, radius * 1.05, 0.0))
    elif shape == 'star':
        outer = _regular(5, radius * 1.45, -90.0)
        inner = _regular(5, radius * 0.87, -54.0)
        return _polygon([point for pair in zip(outer, inner, strict=True) for point in pair])
    elif shape == 'cross':
        return _polygon(_plus(radius * 1.3, radius * 0.4, 0.0))
    elif shape == 'x':
        return _polygon(_plus(radius * 1.3, radius * 0.4, 45.0))
    else:
        raise ValueError(f'未知的标记形状：{shape}')
    return path


def draw_marker(
    painter: QPainter,
    shape: str,
    color: str,
    center: QPointF,
    radius: float = MARKER_RADIUS,
    dashed: bool = False,
) -> None:
    """画一个标记：黑色外描边 + 白色细边 + 彩色填充。

    Args:
        painter: 目标画笔，沿用它当前的变换、裁剪和不透明度。
        shape: 形状名。
        color: 填充色，如 ``#3FA9FF``。
        center: 标记中心。
        radius: 基准半径。
        dashed: 白边画成虚线，表示概率刷新；黑色外描边仍是实线，轮廓不变。
    """
    path = marker_path(shape, radius)
    path.translate(center)
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(
        QColor(0, 0, 0, 220), radius * 0.65,
        Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin,
    ))
    painter.drawPath(path)
    border = QPen(
        QColor(255, 255, 255, 240), radius * 0.3,
        Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin,
    )
    if dashed:
        border.setCapStyle(Qt.PenCapStyle.FlatCap)
        border.setDashPattern(DASH_PATTERN)
    painter.setPen(border)
    painter.setBrush(QBrush(QColor(color)))
    painter.drawPath(path)
    painter.restore()
