"""Build data/ghostblood.ico, the Windows app icon, from the title-bar sigil.

The sigil (data/ghostblood-icon-mask.png) is drawn in the app's highlight red
(#76201F, themes.py selection_bg), the same way the title bar shows it, on a
transparent square, at the sizes Windows uses. The mask file has uneven
padding (10 px left and top, none right and bottom), so the sigil is cropped
to its own pixels first and then centred with an even margin. Needs Pillow (not an app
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
MARGIN = 0.06  # of the square's side, on every edge
SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def main() -> int:
    mask = Image.open(MASK).convert("RGBA")
    alpha = mask.split()[3]
    alpha = alpha.crop(alpha.getbbox())
    sigil = Image.new("RGBA", alpha.size, RED + (255,))
    sigil.putalpha(alpha)
    # Scale up before compositing so the centring is exact at 256 px.
    inner = round(256 * (1 - 2 * MARGIN))
    factor = inner / max(sigil.size)
    sigil = sigil.resize(
        (round(sigil.width * factor), round(sigil.height * factor)), Image.LANCZOS
    )
    square = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    square.alpha_composite(sigil, ((256 - sigil.width) // 2, (256 - sigil.height) // 2))
    square.save(TARGET, format="ICO", sizes=SIZES)
    print(f"Wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
