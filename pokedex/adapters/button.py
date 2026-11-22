"""Button adapter: one push button on a GPIO pin, read through libgpiod.

The button connects the pin to ground: the pin's pull-up keeps it high, a push
pulls it low. The kernel debounces each edge; the GestureDetector does the rest.
"""

import logging
import threading
from collections.abc import Callable
from datetime import timedelta

from pokedex.config import ButtonConfig
from pokedex.ports import ButtonEdge, Clock

log = logging.getLogger(__name__)

DEBOUNCE = timedelta(milliseconds=10)


class GpioButton:
    def __init__(self, config: ButtonConfig, clock: Clock) -> None:
        self._pin = config.gpio_pin
        self._clock = clock

    def listen(self, on_edge: Callable[[ButtonEdge], None]) -> None:
        """Claim the pin now (a wiring or permission problem raises here), then
        report edges from a background thread."""
        import gpiod
        import gpiodevice
        from gpiod.line import Bias, Edge

        settings = gpiod.LineSettings(
            edge_detection=Edge.BOTH, bias=Bias.PULL_UP, debounce_period=DEBOUNCE
        )
        lines, _offset = gpiodevice.get_pin(self._pin, "pokedex-button", settings)

        def watch() -> None:
            try:
                while True:
                    for event in lines.read_edge_events():  # blocks until an edge
                        pressed = event.event_type is event.Type.FALLING_EDGE
                        on_edge(ButtonEdge(pressed=pressed, at=self._clock.now()))
            except Exception:
                log.exception("the button stopped reporting")

        threading.Thread(target=watch, name="button", daemon=True).start()
