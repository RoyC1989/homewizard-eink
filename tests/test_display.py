import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from display import Screen, to_epd_buffer


def reference_buffer(image):
    """The original pixel-by-pixel conversion from the Waveshare driver (landscape case)."""
    width, height = 128, 296
    buf = [0xFF] * (width // 8 * height)
    mono = image.convert("1")
    pixels = mono.load()
    for y in range(mono.size[1]):
        for x in range(mono.size[0]):
            if pixels[x, y] == 0:
                buf[(y + (height - x - 1) * width) // 8] &= ~(0x80 >> (y % 8))
    return bytes(buf)


def frame(text="frame"):
    image = Image.new("1", (296, 128), 255)
    ImageDraw.Draw(image).text((10, 10), text, fill=0)
    return image


class FakePanel:
    def __init__(self):
        self.refreshes = []  # "full" or "partial" for each displayed frame

    def show(self, buffer, full):
        self.refreshes.append("full" if full else "partial")


class ToEpdBufferTest(unittest.TestCase):
    def test_matches_the_original_driver_conversion(self):
        # Given a landscape frame with an asymmetric pattern
        image = frame("asymmetric 123")
        ImageDraw.Draw(image).rectangle((200, 90, 290, 120), fill=0)

        # When it is converted for the panel
        buffer = to_epd_buffer(image)

        # Then the bytes equal the original driver's output
        self.assertEqual(buffer, reference_buffer(image))


class ScreenTest(unittest.TestCase):
    def test_an_unchanged_frame_is_not_sent_again(self):
        # Given a screen that has shown a frame
        panel = FakePanel()
        screen = Screen(panel, full_refresh_every=10)
        screen.show(frame())

        # When the same frame is shown again
        sent = screen.show(frame())

        # Then the panel is not updated
        self.assertFalse(sent)
        self.assertEqual(len(panel.refreshes), 1)

    def test_every_nth_update_is_a_full_refresh(self):
        # Given a screen that does a full refresh every 3 updates
        panel = FakePanel()
        screen = Screen(panel, full_refresh_every=3)

        # When 4 different frames are shown
        for number in range(4):
            screen.show(frame(str(number)))

        # Then the first and the fourth are full refreshes
        self.assertEqual(panel.refreshes, ["full", "partial", "partial", "full"])

    def test_a_shown_frame_is_copied_to_the_frame_path(self):
        # Given a screen with a frame path
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sub" / "frame.png"
            screen = Screen(FakePanel(), full_refresh_every=10, frame_path=path)

            # When a frame is shown
            screen.show(frame())

            # Then the copy holds the same picture
            with Image.open(path) as saved:
                self.assertEqual(to_epd_buffer(saved), to_epd_buffer(frame()))

    def test_a_failing_frame_copy_does_not_stop_the_display(self):
        # Given a frame path that cannot be written (its parent is a file)
        with tempfile.NamedTemporaryFile() as blocker:
            panel = FakePanel()
            screen = Screen(panel, full_refresh_every=10, frame_path=Path(blocker.name) / "frame.png")

            # When two frames are shown
            screen.show(frame("one"))
            screen.show(frame("two"))

            # Then both reached the panel
            self.assertEqual(len(panel.refreshes), 2)


if __name__ == "__main__":
    unittest.main()
