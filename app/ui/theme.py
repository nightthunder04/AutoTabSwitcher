"""Light and dark blue-and-white themes implemented as Qt style sheets."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication


@dataclass(frozen=True)
class Palette:
    name: str
    background: str
    surface: str
    surface_alt: str
    border: str
    text: str
    muted: str
    primary: str
    primary_hover: str
    primary_text: str
    primary_soft: str
    success: str
    success_soft: str
    warning: str
    warning_soft: str
    danger: str
    danger_soft: str
    neutral_soft: str


LIGHT = Palette(
    name="light",
    background="#F3F6FB",
    surface="#FFFFFF",
    surface_alt="#F8FAFD",
    border="#E2E8F2",
    text="#0F172A",
    muted="#64748B",
    primary="#2563EB",
    primary_hover="#1D4ED8",
    primary_text="#FFFFFF",
    primary_soft="#E0EAFF",
    success="#15803D",
    success_soft="#DCFCE7",
    warning="#B45309",
    warning_soft="#FEF3C7",
    danger="#DC2626",
    danger_soft="#FEE2E2",
    neutral_soft="#EEF2F7",
)

DARK = Palette(
    name="dark",
    background="#0B1220",
    surface="#121B2E",
    surface_alt="#0F1727",
    border="#22304A",
    text="#E2E8F0",
    muted="#94A3B8",
    primary="#3B82F6",
    primary_hover="#60A5FA",
    primary_text="#FFFFFF",
    primary_soft="#172B52",
    success="#4ADE80",
    success_soft="#123524",
    warning="#FBBF24",
    warning_soft="#3A2A0B",
    danger="#F87171",
    danger_soft="#3B1418",
    neutral_soft="#1C2740",
)


def resolve_palette(theme_setting: str) -> Palette:
    if theme_setting == "dark":
        return DARK
    if theme_setting == "light":
        return LIGHT
    hints = QGuiApplication.styleHints()
    if hints is not None and hints.colorScheme() == Qt.ColorScheme.Dark:
        return DARK
    return LIGHT


def status_colors(p: Palette) -> dict[str, tuple[str, str]]:
    """state value -> (foreground, background) for status pills."""
    return {
        "stopped": (p.muted, p.neutral_soft),
        "paused": (p.warning, p.warning_soft),
        "monitoring": (p.primary, p.primary_soft),
        "switching": (p.success, p.success_soft),
    }


def build_stylesheet(p: Palette) -> str:
    return f"""
    QWidget {{
        color: {p.text};
        font-family: "Segoe UI", "Segoe UI Variable", sans-serif;
        font-size: 10pt;
    }}
    QMainWindow, QScrollArea, QWidget#Page {{
        background: {p.background};
    }}
    QScrollArea {{ border: none; }}
    QFrame#Card {{
        background: {p.surface};
        border: 1px solid {p.border};
        border-radius: 14px;
    }}
    QLabel {{ background: transparent; }}
    QLabel#AppTitle {{ font-size: 19pt; font-weight: 700; }}
    QLabel#AppSubtitle {{ color: {p.muted}; font-size: 10pt; }}
    QLabel#CardTitle {{ font-size: 11.5pt; font-weight: 600; }}
    QLabel#Caption {{
        color: {p.muted}; font-size: 8.5pt; font-weight: 600; letter-spacing: 0.5px;
    }}
    QLabel#StatValue {{ font-size: 22pt; font-weight: 600; }}
    QLabel#Hint, QLabel#Muted {{ color: {p.muted}; font-size: 9pt; }}
    QLabel#RowKey {{ color: {p.muted}; }}
    QLabel#RowValue {{ font-weight: 600; }}
    QLabel#StatusPill {{
        border-radius: 13px; padding: 4px 14px; font-weight: 700; font-size: 9.5pt;
    }}
    QLabel#Dot {{ font-size: 12pt; }}
    QFrame#Divider {{ background: {p.border}; max-height: 1px; min-height: 1px; border: none; }}

    QPushButton {{
        border-radius: 9px; padding: 9px 18px; font-weight: 600;
        border: 1px solid {p.border}; background: {p.surface}; color: {p.text};
    }}
    QPushButton:hover {{ background: {p.surface_alt}; border-color: {p.primary}; }}
    QPushButton:disabled {{ color: {p.muted}; background: {p.surface_alt}; border-color: {p.border}; }}
    QPushButton[variant="primary"] {{
        background: {p.primary}; color: {p.primary_text}; border: 1px solid {p.primary};
    }}
    QPushButton[variant="primary"]:hover {{ background: {p.primary_hover}; border-color: {p.primary_hover}; }}
    QPushButton[variant="primary"]:disabled {{
        background: {p.primary_soft}; color: {p.muted}; border-color: {p.primary_soft};
    }}
    QPushButton[variant="danger"] {{ color: {p.danger}; }}
    QPushButton[variant="danger"]:hover {{ background: {p.danger_soft}; border-color: {p.danger}; }}
    QPushButton[variant="danger"]:disabled {{ color: {p.muted}; }}
    QPushButton[variant="link"] {{
        border: none; background: transparent; color: {p.primary}; padding: 4px 6px;
    }}
    QPushButton[variant="link"]:hover {{ text-decoration: underline; }}

    QSpinBox, QComboBox {{
        background: {p.surface_alt}; border: 1px solid {p.border}; border-radius: 8px;
        padding: 6px 10px; min-height: 20px;
    }}
    QSpinBox:focus, QComboBox:focus {{ border-color: {p.primary}; }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{
        background: {p.surface}; border: 1px solid {p.border}; selection-background-color: {p.primary_soft};
        selection-color: {p.text}; outline: none;
    }}
    QCheckBox {{ spacing: 8px; }}
    QCheckBox::indicator {{
        width: 18px; height: 18px; border-radius: 5px; border: 1px solid {p.border};
        background: {p.surface_alt};
    }}
    QCheckBox::indicator:checked {{ background: {p.primary}; border-color: {p.primary}; }}
    QCheckBox::indicator:hover {{ border-color: {p.primary}; }}

    QProgressBar {{
        background: {p.neutral_soft}; border: none; border-radius: 3px; max-height: 6px;
    }}
    QProgressBar::chunk {{ background: {p.primary}; border-radius: 3px; }}

    QListWidget {{
        background: transparent; border: none; outline: none;
    }}
    QListWidget::item {{ padding: 5px 2px; border-bottom: 1px solid {p.border}; }}
    QListWidget::item:selected {{ background: transparent; color: {p.text}; }}

    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 4px; min-height: 30px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QToolTip {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border}; padding: 4px; }}
    """
