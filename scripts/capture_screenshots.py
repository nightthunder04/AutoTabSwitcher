"""Render the real dashboard widgets to PNG files for the README.

The dashboard is built from the production classes and fed representative
scheduler snapshots (the same objects the live app produces), then captured
with QWidget.grab(). Nothing is shown on screen.

    python scripts/capture_screenshots.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QScrollArea  # noqa: E402

from app.browser.host_registration import RegistrationStatus  # noqa: E402
from app.config.settings_store import AppSettings  # noqa: E402
from app.core.scheduler import SchedulerSnapshot, SchedulerState  # noqa: E402
from app.core.tab_controller import SwitchResult  # noqa: E402
from app.ui.dashboard import DashboardView  # noqa: E402
from app.ui.settings import SettingsPanel  # noqa: E402
from app.ui.theme import DARK, LIGHT, build_stylesheet  # noqa: E402

OUTPUT = ROOT / "docs" / "screenshots"


def build_view(app: QApplication, palette, snapshot: SchedulerSnapshot, width: int, height: int) -> DashboardView:
    app.setStyleSheet(build_stylesheet(palette))
    settings = AppSettings(browser_selection="both")
    panel = SettingsPanel()
    panel.load(settings)
    view = DashboardView(panel)
    view.set_palette(palette)
    view.update_settings_overview(settings)
    view.update_connections({"chrome": "1.0.0", "edge": "1.0.0"})
    view.update_registration(
        [RegistrationStatus("chrome", True, None, "Registered"), RegistrationStatus("edge", True, None, "Registered")],
        "cknmhofndjicmjfdpehhljocapahkgkp",
    )
    view.update_last_switch(SwitchResult("chrome", "r1", ok=True, switched=True, tab_position=4, tab_count=9, window_count=2))
    for message in (
        "Browser bridge ready - waiting for the extension",
        "Google Chrome extension connected",
        "Microsoft Edge extension connected",
        "Monitoring started",
        "Idle threshold reached - tab switching active",
        "Google Chrome: switched to tab 4 of 9 across 2 windows",
    ):
        view.add_activity(message)
    view.update_snapshot(snapshot)
    # Lay the page out inside a scroll area exactly like MainWindow does, so the
    # responsive breakpoints see the real viewport width.
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(view)
    scroll.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    scroll.resize(width, height)
    scroll.show()  # lays the widgets out without putting them on screen
    app.processEvents()
    scroll.resize(width, max(height, view.heightForWidth(width), view.minimumSizeHint().height()))
    app.processEvents()
    view._scroll_holder = scroll  # keep the scroll area alive while capturing
    return view


def main() -> int:
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    switching = SchedulerSnapshot(SchedulerState.SWITCHING, 1923, 1800, 300, 0.0, 187, 3)
    monitoring = SchedulerSnapshot(SchedulerState.MONITORING, 742, 1800, 300, 1058, 1058, 0)
    shots = [
        ("dashboard_light.png", LIGHT, switching, 1180, 860),
        ("dashboard_dark.png", DARK, monitoring, 1180, 860),
        ("dashboard_compact.png", LIGHT, monitoring, 640, 1500),
    ]
    for name, palette, snapshot, width, height in shots:
        view = build_view(app, palette, snapshot, width, height)
        view.grab().save(str(OUTPUT / name))
        print(f"wrote docs/screenshots/{name}")
        view._scroll_holder.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
