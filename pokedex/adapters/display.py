"""Display adapter: an ST7789 SPI panel through Pimoroni's ``st7789`` driver (MIT).

The driver is imported, and the panel switched on, at the first ``show``:
that is the first thing ``run`` does, before any heavy import.
"""

from PIL.Image import Image

from pokedex.config import DisplayConfig
from pokedex.screens import fit_to_panel


class St7789Display:
    def __init__(self, config: DisplayConfig) -> None:
        self._config = config
        self._panel = None

    def show(self, image: Image) -> None:
        if self._panel is None:
            self._panel = self._open()
        self._panel.display(fit_to_panel(image, self._config.width, self._config.height))

    def _open(self):  # type: ignore[no-untyped-def]
        import st7789

        c = self._config
        panel = st7789.ST7789(
            port=c.spi_port,
            cs=c.spi_cs,
            dc=c.dc_pin,
            rst=c.reset_pin,
            backlight=c.backlight_pin,
            width=c.width,
            height=c.height,
            rotation=c.rotation,
            invert=c.invert,
            spi_speed_hz=c.spi_speed_hz,
        )
        panel.set_backlight(True)  # the driver leaves it off
        return panel
