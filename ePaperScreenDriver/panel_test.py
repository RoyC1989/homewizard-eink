#!/usr/bin/python3
"""Shows a test image with one panel driver, to find out which panel is connected.

    sudo systemctl stop eInkDisplay
    sudo python3 panel_test.py 2in9_v2      (or 2in9)
    sudo systemctl start eInkDisplay

The right driver draws the test image sharply: black text on white, a frame along the
edges. A wrong one leaves the old image, shows noise or nothing at all; that does no harm.
"""
import sys

from PIL import Image, ImageDraw

from display import to_epd_buffer
from panels import PANELS, info, open_panel
from render import font


def test_image(key: str, step: str) -> Image.Image:
    panel = info(key)
    width, height = panel.size
    image = Image.new("1", panel.size, 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width - 1, height - 1))
    draw.rectangle((3, 3, width - 4, height - 4))
    draw.text((10, 10), f"Test {key}", font=font(24))
    draw.text((10, 42), panel.name, font=font(12))
    draw.text((10, 62), "Sharp? Then this is your panel.", font=font(12))
    for x in range(10, width - 10, 4):  # fine stripes show blur at once
        draw.line((x, 84, x, 96))
    draw.text((10, 104), step, font=font(12))
    return image


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in PANELS:
        print(f"Usage: panel_test.py <{'|'.join(PANELS)}>", file=sys.stderr)
        return 2
    key = sys.argv[1]
    panel = open_panel(key)
    panel.show(to_epd_buffer(test_image(key, "full refresh")), full=True)
    if info(key).partial_refresh:
        panel.show(to_epd_buffer(test_image(key, "full refresh, then partial refresh OK")), full=False)
    print(f"Test image sent with driver {key}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
