"""Display adapter: an ST7789 SPI panel through Pimoroni's ``st7789`` driver (MIT).

The driver is imported, and the panel switched on, at the first ``show``:
that is the first thing ``run`` does, before any heavy import.

The reset pin is ours, not the driver's: the driver claims it low (panel held
in reset) and never raises it, so a panel with RST wired shows nothing but its
backlight. We pulse it, hold it high for the life of the process, and tell the
driver there is no reset pin.

The first image goes through the driver, which draws the whole panel (the
black bands too). After that only the 240×240 screen is sent, in one
``writebytes2`` call: about 28 ms instead of 56 ms on a Pi 3B+, which is what
lets the Preview run at about 10 pictures per second (#68). The driver's own
send turns every byte into a Python object and sends the unchanging bands.
"""

import time

from PIL.Image import Image

from pokedex.config import DisplayConfig
from pokedex.screens import fit_to_panel

RESET_LOW_S = 0.01  # ST7789 datasheet: a reset pulse of at least 10 µs
RESET_WAKE_S = 0.12  # and up to 120 ms before it takes commands


class St7789Display:
    def __init__(self, config: DisplayConfig) -> None:
        self._config = config
        self._panel = None
        self._reset_line = None  # kept: releasing the request could drop the pin

    def show(self, image: Image) -> None:
        c = self._config
        if self._panel is None:
            self._panel = self._open()
            self._panel.display(fit_to_panel(image, c.width, c.height))
            return
        if image.width > c.width or image.height > c.height:  # a smaller panel: centre only
            self._panel.display(fit_to_panel(image, c.width, c.height))
            return
        # Centred, so the window is the same at 0° and 180°.
        x0, y0 = (c.width - image.width) // 2, (c.height - image.height) // 2
        data = self._panel.image_to_data(image, c.rotation)
        self._panel.set_window(x0, y0, x0 + image.width - 1, y0 + image.height - 1)
        self._panel.set_pin(self._panel._dc, True)  # what follows is pixel data
        self._panel._spi.writebytes2(data)

    def _open(self):  # type: ignore[no-untyped-def]
        import st7789

        c = self._config
        self._reset_line = _reset(c.reset_pin)
        panel = st7789.ST7789(
            port=c.spi_port,
            cs=c.spi_cs,
            dc=c.dc_pin,
            rst=None,  # see the module docstring
            backlight=c.backlight_pin,
            width=c.width,
            height=c.height,
            rotation=c.rotation,
            invert=c.invert,
            spi_speed_hz=c.spi_speed_hz,
        )
        panel.set_backlight(True)  # the driver leaves it off
        return panel


def _reset(pin: int):  # type: ignore[no-untyped-def]
    """Pulse the panel's reset pin low, then hold it high; return the claimed line."""
    import gpiod
    import gpiodevice
    from gpiod.line import Direction, Value

    settings = gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.INACTIVE)
    lines, offset = gpiodevice.get_pin(pin, "pokedex-display-rst", settings)
    time.sleep(RESET_LOW_S)
    lines.set_value(offset, Value.ACTIVE)
    time.sleep(RESET_WAKE_S)
    return lines
