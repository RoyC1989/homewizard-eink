#!/usr/bin/env python3
"""Draws the app icons (PNG) from the same shapes as web/static/icon.svg.

Run after changing the icon: .venv/bin/python tools/make_icons.py
- icon-192.png, icon-512.png: rounded square, like the SVG (browsers, Windows, Mac);
- icon-maskable-512.png: full square, bolt inside the safe circle (Android crops it);
- apple-touch-icon.png (180): full square; iOS rounds the corners itself.
"""
from pathlib import Path

from PIL import Image, ImageDraw

BLUE = (37, 99, 235, 255)
WHITE = (255, 255, 255, 255)
BOLT = [(18, 4), (8, 18), (15, 18), (13, 28), (23, 14), (16, 14)]  # icon.svg, 32 x 32
OVERSAMPLE = 4
STATIC = Path(__file__).resolve().parent.parent / "web" / "static"


def draw(size: int, rounded: bool, bolt_scale: float) -> Image.Image:
    big = size * OVERSAMPLE
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    canvas = ImageDraw.Draw(image)
    if rounded:
        canvas.rounded_rectangle((0, 0, big - 1, big - 1), radius=big * 7 // 32, fill=BLUE)
    else:
        canvas.rectangle((0, 0, big, big), fill=BLUE)
    unit = big / 32
    canvas.polygon([((16 + (x - 16) * bolt_scale) * unit, (16 + (y - 16) * bolt_scale) * unit) for x, y in BOLT], fill=WHITE)
    return image.resize((size, size), Image.LANCZOS)


def main() -> None:
    draw(192, True, 1.0).save(STATIC / "icon-192.png", optimize=True)
    draw(512, True, 1.0).save(STATIC / "icon-512.png", optimize=True)
    draw(512, False, 0.8).save(STATIC / "icon-maskable-512.png", optimize=True)
    draw(180, False, 0.85).convert("RGB").save(STATIC / "apple-touch-icon.png", optimize=True)


if __name__ == "__main__":
    main()
