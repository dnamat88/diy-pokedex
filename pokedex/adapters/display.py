"""Display adapter: an ST7789 SPI panel through Pimoroni's ``st7789`` driver (MIT).

The driver is imported, and the panel switched on, at the first ``show``:
that is the first thing ``run`` does, before any heavy import.

The reset pin is ours, not the driver's: the driver claims it low (panel held
in reset) and never raises it, so a panel with RST wired shows nothing but its
backlight. We pulse it, hold it high for the life of the process, and tell the
driver there is no reset pin.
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
        if self._panel is None:
            self._panel = self._open()
        self._panel.display(fit_to_panel(image, self._config.width, self._config.height))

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
