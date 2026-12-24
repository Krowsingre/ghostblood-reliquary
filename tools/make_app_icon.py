"""Build data/ghostblood.ico, the Windows app icon, from the title-bar sigil.

The sigil (data/ghostblood-icon-mask.png) is drawn in the app's highlight red
(#76201F, themes.py selection_bg), the same way the title bar shows it, on a
transparent square, at the sizes Windows uses. Needs Pillow (not an app
dependency). Run again if the sigil changes:
    python tools/make_app_icon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MASK = ROOT / "data" / "ghostblood-icon-mask.png"
TARGET = ROOT / "data" / "ghostblood.ico"
RED = (0x76, 0x20, 0x1F)
SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def main() -> int:
    mask = Image.open(MASK).convert("RGBA")
    sigil = Image.new("RGBA", mask.size, RED + (255,))
    sigil.putalpha(mask.split()[3])
    side = max(mask.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.alpha_composite(sigil, ((side - mask.width) // 2, (side - mask.height) // 2))
    square.resize((256, 256), Image.LANCZOS).save(TARGET, format="ICO", sizes=SIZES)
    print(f"Wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
