"""Reusable building blocks for the dashboard: cards, stat tiles and status pills."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtGui import QColor, QPainter, QPaintEvent

from app.ui.theme import Palette, status_colors


class ElidedLabel(QLabel):
    """Single-line label that shrinks with an ellipsis; the full text is in the tooltip."""

    MINIMUM_WIDTH = 60

    def setText(self, text: str) -> None:  # noqa: N802 (Qt naming)
        super().setText(text)
        self.setToolTip(text)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), self.MINIMUM_WIDTH), hint.height())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        rect = self.contentsRect()
        elided = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(rect, int(self.alignment()), elided)


class Card(QFrame):
    """Rounded surface with an optional title."""

    def __init__(self, title: Optional[str] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(15, 23, 42, 18))
        self.setGraphicsEffect(shadow)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 18, 20, 18)
        self.body.setSpacing(12)
        if title:
            heading = QLabel(title)
            heading.setObjectName("CardTitle")
            self.body.addWidget(heading)


class StatCard(Card):
    """Caption + large value + hint, optionally with a progress bar."""

    def __init__(self, caption: str, with_progress: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.body.setSpacing(6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._caption = QLabel(caption.upper())
        self._caption.setObjectName("Caption")
        self._value = QLabel("--:--")
        self._value.setObjectName("StatValue")
        self._hint = QLabel(" ")
        self._hint.setObjectName("Hint")
        self._hint.setWordWrap(True)
        self.body.addWidget(self._caption)
        self.body.addWidget(self._value)
        self._progress: Optional[QProgressBar] = None
        if with_progress:
            self._progress = QProgressBar()
            self._progress.setRange(0, 1000)
            self._progress.setTextVisible(False)
            self.body.addWidget(self._progress)
        self.body.addWidget(self._hint)
        self.body.addStretch(1)

    def set_value(self, value: str, hint: str = " ") -> None:
        self._value.setText(value)
        self._hint.setText(hint or " ")

    def set_progress(self, fraction: float) -> None:
        if self._progress is not None:
            self._progress.setValue(int(max(0.0, min(1.0, fraction)) * 1000))


class StatusPill(QLabel):
    """Coloured badge showing the monitoring state."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("StatusPill")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._palette: Optional[Palette] = None
        self._state = "stopped"
        self._text = "Stopped"

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._render()

    def set_state(self, state_value: str, text: str) -> None:
        self._state = state_value
        self._text = text
        self._render()

    def _render(self) -> None:
        self.setText(f"●  {self._text}")
        if self._palette is None:
            return
        foreground, background = status_colors(self._palette)[self._state]
        self.setStyleSheet(f"color: {foreground}; background: {background};")


class KeyValueRow(QWidget):
    """Label on the left, value on the right, used in overview tables."""

    def __init__(self, key: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        self._key = QLabel(key)
        self._key.setObjectName("RowKey")
        self._value = ElidedLabel("-")
        self._value.setObjectName("RowValue")
        self._value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._key)
        layout.addStretch(1)
        layout.addWidget(self._value)

    def set_value(self, value: str, color: Optional[str] = None) -> None:
        self._value.setText(value)
        self._value.setStyleSheet(f"color: {color};" if color else "")


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFrameShape(QFrame.Shape.NoFrame)
    return line


def make_button(text: str, variant: str = "secondary", tooltip: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setProperty("variant", variant)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if tooltip:
        button.setToolTip(tooltip)
    return button
