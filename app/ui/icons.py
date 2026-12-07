"""Application icon, drawn with QPainter so no binary assets are required at runtime."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def paint_app_icon(size: int, badge_color: Optional[str] = None) -> QPixmap:
    """Blue rounded tile with a browser window and a rotation arrow."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = float(size)

    gradient = QLinearGradient(0, 0, s, s)
    gradient.setColorAt(0.0, QColor("#3B82F6"))
    gradient.setColorAt(1.0, QColor("#1D4ED8"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(gradient))
    painter.drawRoundedRect(QRectF(0, 0, s, s), s * 0.22, s * 0.22)

    white = QColor("#FFFFFF")
    # Tabs on top of the browser window.
    painter.setBrush(white)
    painter.drawRoundedRect(QRectF(s * 0.17, s * 0.20, s * 0.26, s * 0.14), s * 0.04, s * 0.04)
    faded = QColor(255, 255, 255, 140)
    painter.setBrush(faded)
    painter.drawRoundedRect(QRectF(s * 0.46, s * 0.22, s * 0.20, s * 0.12), s * 0.04, s * 0.04)

    # Browser window outline.
    painter.setBrush(Qt.BrushStyle.NoBrush)
    pen = QPen(white, max(1.0, s * 0.06))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.drawRoundedRect(QRectF(s * 0.17, s * 0.30, s * 0.66, s * 0.50), s * 0.06, s * 0.06)

    # Rotation arrow inside the window.
    if size >= 24:
        arc_pen = QPen(white, max(1.0, s * 0.055))
        arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        radius = s * 0.13
        center = QPointF(s * 0.50, s * 0.555)
        arc_rect = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
        path = QPainterPath()
        path.arcMoveTo(arc_rect, 120)
        path.arcTo(arc_rect, 120, -270)
        painter.drawPath(path)
        end = path.currentPosition()
        head = s * 0.075
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(white)
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(end.x() - head, end.y() - head * 0.2),
                    QPointF(end.x() + head * 0.9, end.y() - head * 0.6),
                    QPointF(end.x() + head * 0.1, end.y() + head * 0.9),
                ]
            )
        )

    if badge_color:
        badge = s * 0.34
        painter.setPen(QPen(QColor("#FFFFFF"), max(1.0, s * 0.05)))
        painter.setBrush(QColor(badge_color))
        painter.drawEllipse(QRectF(s - badge - s * 0.02, s - badge - s * 0.02, badge, badge))

    painter.end()
    return pixmap


def create_app_icon(badge_color: Optional[str] = None) -> QIcon:
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(paint_app_icon(size, badge_color))
    return icon
