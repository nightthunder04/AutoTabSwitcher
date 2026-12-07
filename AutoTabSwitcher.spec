# PyInstaller build definition.  Build with:  pyinstaller AutoTabSwitcher.spec --noconfirm
#
# Produces dist/AutoTabSwitcher/ containing:
#   AutoTabSwitcher.exe      - the dashboard (windowed)
#   AutoTabSwitcherHost.exe  - the native messaging host (console subsystem, required for stdio)
#   browser_extension/       - the unpacked extension to load in Chrome/Edge
#   _internal/               - shared Python runtime and libraries
# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

ROOT = Path(SPECPATH)
ICON = str(ROOT / "assets" / "app_icon.ico")
EXCLUDED = ["tkinter", "unittest", "pydoc", "test", "pytest"]
QT_EXCLUDED = [
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.QtSvg",
    "PySide6.QtOpenGL", "PySide6.QtDBus", "PySide6.QtWebEngineCore",
]

gui = Analysis(
    [str(ROOT / "app" / "main.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "app" / "config" / "settings.json"), "app/config")],
    hiddenimports=["app.application"],
    excludes=EXCLUDED + QT_EXCLUDED,
    noarchive=False,
)
host = Analysis(
    [str(ROOT / "app" / "browser" / "native_host.py")],
    pathex=[str(ROOT)],
    excludes=EXCLUDED + ["PySide6", "shiboken6"],
    noarchive=False,
)

gui_pyz = PYZ(gui.pure)
host_pyz = PYZ(host.pure)

gui_exe = EXE(
    gui_pyz,
    gui.scripts,
    [],
    exclude_binaries=True,
    name="AutoTabSwitcher",
    icon=ICON,
    console=False,
    upx=False,
)
host_exe = EXE(
    host_pyz,
    host.scripts,
    [],
    exclude_binaries=True,
    name="AutoTabSwitcherHost",
    icon=ICON,
    console=True,  # browsers talk to the host over stdin/stdout
    upx=False,
)

COLLECT(
    gui_exe,
    gui.binaries,
    gui.datas,
    host_exe,
    host.binaries,
    host.datas,
    name="AutoTabSwitcher",
    upx=False,
)
