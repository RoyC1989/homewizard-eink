# /*****************************************************************************
# * | File        :	  EPD_1in54.py
# * | Author      :   Waveshare team
# * | Function    :   Hardware underlying interface
# * | Info        :
# *----------------
# * |	This version:   V2.0
# * | Date        :   2018-11-01
# * | Info        :   
# * 1.Remove:
#   digital_write(self, pin, value)
#   digital_read(self, pin)
#   delay_ms(self, delaytime)
#   set_lut(self, lut)
#   self.lut = self.lut_full_update
# ******************************************************************************/
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documnetation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to  whom the Software is
# furished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS OR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.
#


# Changed for this project: GPIO through lgpio instead of RPi.GPIO, so the same code runs
# on every Raspberry Pi from the Zero to the Pi 5; the GPIO chip is found by its label.
# The chip select stays with the SPI driver (CE0); PWR powers newer HAT revisions.
import os
import time
from pathlib import Path

RST_PIN = 17
DC_PIN = 25
BUSY_PIN = 24
PWR_PIN = 18  # HAT rev 2.3+ switches the panel's power with it; unused on older boards
HIGH, LOW = 1, 0

_gpio = None  # the lgpio module, once opened
_chip = None
SPI = None


def is_pi_gpio(label: str) -> bool:
    """The SoC's own GPIO controller: bcm2835 (Zero to 3), bcm2711 (4), rp1 (5)."""
    return label.startswith("pinctrl-")


def open_chip(gpio, numbers):
    """Handle of the first GPIO chip whose label is the Pi's own controller."""
    for number in numbers:
        try:
            handle = gpio.gpiochip_open(number)
        except gpio.error:
            continue
        if is_pi_gpio(gpio.gpio_get_chip_info(handle)[3]):
            return handle
        gpio.gpiochip_close(handle)
    raise RuntimeError("no Raspberry Pi GPIO controller found (is this a Raspberry Pi?)")


def chip_numbers(dev=Path("/dev")):
    """gpiochipN devices in order, without aliases (Pi OS links gpiochip4 to gpiochip0)."""
    return sorted(int(path.name[8:]) for path in dev.glob("gpiochip*")
                  if path.name[8:].isdigit() and not path.is_symlink())


def digital_write(pin, value):
    _gpio.gpio_write(_chip, pin, value)


def digital_read(pin):
    return _gpio.gpio_read(_chip, pin)


def delay_ms(delaytime):
    time.sleep(delaytime / 1000.0)


def spi_writebyte(data):
    SPI.writebytes(data)


def spi_writebytes2(data):
    SPI.writebytes2(data)


def module_init():
    """Opens GPIO and SPI once; later calls (one per frame) do nothing."""
    global _gpio, _chip, SPI
    if _chip is not None:
        return 0
    if "LG_WD" not in os.environ:
        # lgpio keeps a small file in its working folder: in RAM (not the SD card), per user
        folder = Path(f"/dev/shm/lgpio-{os.getuid()}")
        folder.mkdir(mode=0o700, exist_ok=True)
        os.environ["LG_WD"] = str(folder)
    import lgpio
    import spidev
    chip = open_chip(lgpio, chip_numbers())
    for pin in (RST_PIN, DC_PIN, PWR_PIN):
        lgpio.gpio_claim_output(chip, pin, LOW if pin == DC_PIN else HIGH)
    lgpio.gpio_claim_input(chip, BUSY_PIN)
    spi = spidev.SpiDev(0, 0)
    spi.max_speed_hz = 2000000
    spi.mode = 0b00
    _gpio, _chip, SPI = lgpio, chip, spi
    return 0

### END OF FILE ###
