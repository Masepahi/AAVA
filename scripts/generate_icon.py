"""Generate the AAVA application and tray icons (run: python scripts/generate_icon.py).

The design is a rounded teal-to-blue tile with a white voice waveform; the
recording and processing variants only change the tile colour so the tray icon
communicates state at a glance.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "aava" / "assets"
SIZE = 1024

PALETTES = {
    "aava": ((20, 184, 166), (37, 99, 235)),
    "aava_recording": ((248, 113, 113), (185, 28, 28)),
    "aava_processing": ((251, 191, 36), (217, 119, 6)),
}
ICO_SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def _gradient(size: int, start: tuple[int, int, int], end: tuple[int, int, int]) -> Image.Image:
    x = np.linspace(0.0, 1.0, size, dtype=np.float32)[None, :]
    y = np.linspace(0.0, 1.0, size, dtype=np.float32)[:, None]
    t = np.clip(0.25 * x + 0.75 * y, 0.0, 1.0)[..., None]
    c0 = np.array(start, dtype=np.float32)
    c1 = np.array(end, dtype=np.float32)
    rgb = (c0 * (1 - t) + c1 * t).astype(np.uint8)
    return Image.fromarray(rgb, mode="RGB").convert("RGBA")


def build_icon(start: tuple[int, int, int], end: tuple[int, int, int]) -> Image.Image:
    radius = int(SIZE * 0.235)
    tile_mask = Image.new("L", (SIZE, SIZE), 0)
    draw_mask = ImageDraw.Draw(tile_mask)
    draw_mask.rounded_rectangle((0, 0, SIZE - 1, SIZE - 1), radius=radius, fill=255)

    tile = _gradient(SIZE, start, end)

    # Soft diagonal highlight in the top-left for depth.
    highlight = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    hd = ImageDraw.Draw(highlight)
    hd.ellipse((-SIZE * 0.35, -SIZE * 0.55, SIZE * 0.72, SIZE * 0.52), fill=(255, 255, 255, 36))
    highlight = highlight.filter(ImageFilter.GaussianBlur(SIZE * 0.06))
    tile = Image.alpha_composite(tile, highlight)

    # Waveform bars with round caps.
    bars = [(0.235, 0.24), (0.355, 0.46), (0.5, 0.66), (0.645, 0.46), (0.765, 0.24)]
    bar_width = int(SIZE * 0.064)
    shadow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for cx, height in bars:
        x = int(cx * SIZE - bar_width / 2)
        half = int(height * SIZE / 2)
        top, bottom = int(SIZE / 2 - half), int(SIZE / 2 + half)
        sd.rounded_rectangle((x, top + int(SIZE * 0.015), x + bar_width, bottom + int(SIZE * 0.015)),
                             radius=bar_width // 2, fill=(0, 0, 0, 70))
    shadow = shadow.filter(ImageFilter.GaussianBlur(SIZE * 0.014))
    tile = Image.alpha_composite(tile, shadow)

    draw = ImageDraw.Draw(tile)
    for cx, height in bars:
        x = int(cx * SIZE - bar_width / 2)
        half = int(height * SIZE / 2)
        top, bottom = int(SIZE / 2 - half), int(SIZE / 2 + half)
        draw.rounded_rectangle((x, top, x + bar_width, bottom), radius=bar_width // 2, fill=(255, 255, 255, 255))

    # Subtle inner border.
    border = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    bd = ImageDraw.Draw(border)
    bd.rounded_rectangle((int(SIZE * 0.012), int(SIZE * 0.012), SIZE - 1 - int(SIZE * 0.012), SIZE - 1 - int(SIZE * 0.012)),
                         radius=int(radius * 0.96), outline=(255, 255, 255, 60), width=int(SIZE * 0.012))
    tile = Image.alpha_composite(tile, border)

    out = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    out.paste(tile, (0, 0), tile_mask)
    return out


def build_small_assets() -> None:
    """Small UI glyphs used by the Qt stylesheet (checkbox tick, combo arrow)."""
    scale = 4
    size = 24 * scale
    arrow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(arrow)
    pts = [(6 * scale, 9 * scale), (12 * scale, 15 * scale), (18 * scale, 9 * scale)]
    draw.line(pts, fill=(147, 166, 194, 255), width=int(2.6 * scale), joint="curve")
    for px, py in pts:
        r = 1.3 * scale
        draw.ellipse((px - r, py - r, px + r, py + r), fill=(147, 166, 194, 255))
    arrow.resize((24, 24), Image.Resampling.LANCZOS).save(ASSETS / "chevron-down.png")

    check = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(check)
    pts = [(5.5 * scale, 12.5 * scale), (10 * scale, 17 * scale), (18.5 * scale, 7.5 * scale)]
    draw.line(pts, fill=(5, 32, 40, 255), width=int(3.0 * scale), joint="curve")
    for px, py in pts:
        r = 1.5 * scale
        draw.ellipse((px - r, py - r, px + r, py + r), fill=(5, 32, 40, 255))
    check.resize((24, 24), Image.Resampling.LANCZOS).save(ASSETS / "check.png")


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    for name, (start, end) in PALETTES.items():
        image = build_icon(start, end)
        if name == "aava":
            image.resize((512, 512), Image.Resampling.LANCZOS).save(ASSETS / "aava.png")
        image.save(ASSETS / f"{name}.ico", format="ICO", sizes=[(s, s) for s in ICO_SIZES])
        print("wrote", ASSETS / f"{name}.ico")
    build_small_assets()
    print("wrote", ASSETS / "chevron-down.png", "and", ASSETS / "check.png")


if __name__ == "__main__":
    main()
