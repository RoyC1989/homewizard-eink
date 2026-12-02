"""Sends frames to the e-paper panel, only when they change."""
import os
from pathlib import Path
from typing import Optional

from PIL import Image


def to_epd_buffer(image: Image.Image) -> bytes:
    """Landscape image -> the panel's portrait 1-bit buffer (1 = white).

    Rotating 90 degrees counter-clockwise maps pixel (x, y) to (y, width - 1 - x),
    which is the layout the Waveshare panels expect.
    """
    return image.convert("1").rotate(90, expand=True).tobytes()


def save_frame(image: Image.Image, path: Path) -> None:
    """Write atomically, so a reader never sees a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    image.save(temporary, format="PNG")
    os.replace(temporary, path)


class Screen:
    """Skips unchanged frames; every Nth update is a full refresh to clear ghosting.

    `panel` is an adapter from panels.py: show(buffer, full).
    """

    def __init__(self, panel, full_refresh_every: int, frame_path: Optional[Path] = None):
        self._panel = panel
        self._full_refresh_every = max(1, full_refresh_every)
        self._frame_path = frame_path
        self._last_buffer: Optional[bytes] = None
        self._updates = 0

    def show(self, image: Image.Image) -> bool:
        buffer = to_epd_buffer(image)
        if buffer == self._last_buffer:
            return False
        full = self._updates % self._full_refresh_every == 0
        self._panel.show(buffer, full)
        self._last_buffer = buffer
        self._updates += 1
        if self._frame_path:
            try:
                save_frame(image, self._frame_path)
            except OSError as error:  # the copy is a debugging aid; never stop the display for it
                print(f"could not save frame to {self._frame_path}, disabling the copy: {error}")
                self._frame_path = None
        return True
