"""Render the application icon to the PNG/ICO files used by the extension and the .exe.

    python scripts/generate_icons.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QGuiApplication, QImage, QImageWriter  # noqa: E402

from app.ui.icons import paint_app_icon  # noqa: E402

EXTENSION_ICON_SIZES = (16, 32, 48, 128)


def main() -> int:
    app = QGuiApplication(sys.argv[:1])  # noqa: F841 - required for QPixmap
    icons_dir = ROOT / "browser_extension" / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)
    for size in EXTENSION_ICON_SIZES:
        path = icons_dir / f"icon{size}.png"
        if not paint_app_icon(size).save(str(path), "PNG"):
            raise RuntimeError(f"Could not write {path}")
        print(f"wrote {path.relative_to(ROOT)}")

    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    paint_app_icon(256).save(str(assets / "app_icon.png"), "PNG")
    if b"ico" in [bytes(fmt) for fmt in QImageWriter.supportedImageFormats()]:
        image: QImage = paint_app_icon(256).toImage()
        if not image.save(str(assets / "app_icon.ico"), "ICO"):
            raise RuntimeError("Could not write app_icon.ico")
        print("wrote assets/app_icon.ico")
    else:
        print("ICO writer not available; skipped assets/app_icon.ico")
    return 0


if __name__ == "__main__":
    sys.exit(main())
