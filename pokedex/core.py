"""The runtime's core: Device, the GestureDetector and the Preview pacing, in their order.

Pure: no threads, Clock or hardware. ``app.py`` boots it once (``start``), then
hands it each item it takes off the queue (``handle``) and carries out the
Commands it returns, in order. ``handle`` before ``start`` is a RuntimeError. Items
are raw button edges, Ticks, Device's other events and Preview pictures.
Commands are Device's effects, except that a ``Render`` becomes a ``Draw`` with
the Preview picture to draw under it already chosen, plus ``AskPreview``.

The order is the core's to decide:

- A button edge goes through the GestureDetector; Device sees the Gestures.
- A Tick goes to Device first, then the GestureDetector's Gestures for a push
  still in progress go to Device, then the Preview pacing decides whether to ask
  for a picture, so it asks under the screen just drawn.
- A Preview picture is drawn under the screen on screen, or dropped; then the
  pacing decides whether to ask for the next one at once, without waiting for
  the next Tick.

The Preview pacing: a picture is asked for only when the last screen drawn
wants the Preview, no picture is on its way and ``1 / preview_fps`` seconds
have passed since the last ask. So at most one picture is ever on its way.
``preview_fps`` of 0 or less turns the Preview off: nothing is ever asked for.

The last picture drawn is kept, so a screen redrawn for another reason (a Voice
ready, a toast gone, No match giving way to Idle) is drawn over it rather than
flashing the plain background. A screen that does not want the Preview (an
Overlay aside) forgets it and ends the stretch: a picture asked for in an
earlier stretch, or arriving under such a screen, is dropped.
"""

from dataclasses import dataclass

from PIL.Image import Image

from pokedex import device
from pokedex.config import Config
from pokedex.device import (
    Effect,
    Event,
    LoadVoice,
    PowerOff,
    Render,
    StartCamera,
    StartReading,
    StartScan,
    StopReading,
    Tick,
)
from pokedex.gestures import GestureDetector
from pokedex.ports import ButtonEdge

# ---- items (what the runtime hands in) ----


@dataclass(frozen=True)
class PreviewPicture:
    """A picture for the Preview, taken at Clock time ``at``."""

    picture: Image
    at: float


type Item = ButtonEdge | Event | PreviewPicture


# ---- commands (what the runtime carries out) ----


@dataclass(frozen=True)
class Draw:
    """Draw ``render``'s screen, over ``picture`` from the Preview if not None."""

    render: Render
    picture: Image | None


@dataclass(frozen=True)
class AskPreview:
    """Ask the Preview worker for one picture; it replies with a ``PreviewPicture``."""


type Command = (
    Draw | AskPreview | StartCamera | StartScan | LoadVoice | StartReading | StopReading | PowerOff
)


class Core:
    def __init__(self, config: Config) -> None:
        self._config = config
        self._state: device.State | None = None  # Device's, from start() on
        self._gestures = GestureDetector(
            hold_s=config.gestures.hold_s, long_hold_s=config.gestures.long_hold_s
        )
        fps = config.camera.preview_fps
        self._period = 1 / fps if fps > 0 else None  # None: no Preview
        self._shown: Render | None = None  # the last screen drawn
        self._on_its_way = False  # a Preview picture was asked for and has not arrived
        self._next_at = 0.0  # Clock time before which the next picture is not asked for
        self._picture: Image | None = None  # the last one drawn, for redraws
        self._stretch = 0  # moves on each time the screen stops wanting the Preview
        self._asked_in = 0  # the stretch the picture on its way was asked for in

    @property
    def preview_on(self) -> bool:
        """Whether the Preview runs at all (``preview_fps`` above 0)."""
        return self._period is not None

    def start(self, now: float) -> list[Command]:
        """Boot: the Commands that get the device going."""
        self._state, effects = device.start(
            self._config.language.boot,
            now=now,
            timing=self._config.timing,
            panel=self._config.display.size,
        )
        return self._commands(effects)

    def handle(self, item: Item) -> list[Command]:
        """The Commands that ``item`` calls for, in the order to carry them out."""
        if self._state is None:
            raise RuntimeError("Core.handle() was called before Core.start()")
        match item:
            case ButtonEdge():
                self._gestures, gestures = self._gestures.edge(item)
                return [c for gesture in gestures for c in self._step(gesture)]
            case Tick(now):
                commands = self._step(item)
                self._gestures, gestures = self._gestures.tick(now)
                commands += [c for gesture in gestures for c in self._step(gesture)]
                return commands + self._ask(now)
            case PreviewPicture(picture, at):
                return self._arrived(picture) + self._ask(at)
            case _:
                return self._step(item)

    def _step(self, event: Event) -> list[Command]:
        assert self._state is not None  # handle() checked start() came first
        self._state, effects = device.step(self._state, event)
        return self._commands(effects)

    def _commands(self, effects: list[Effect]) -> list[Command]:
        return [self._drawing(e) if isinstance(e, Render) else e for e in effects]

    def _drawing(self, render: Render) -> Draw:
        """``render`` is to be drawn, over the last picture if it wants the Preview."""
        if not render.preview and render.overlay is None:
            self._stretch += 1
            self._picture = None
        self._shown = render
        return Draw(render, self._picture if render.preview else None)

    def _ask(self, now: float) -> list[Command]:
        if (
            self._period is None
            or self._shown is None
            or not self._shown.preview
            or self._on_its_way
            or now < self._next_at
        ):
            return []
        self._on_its_way = True
        self._asked_in = self._stretch
        self._next_at = now + self._period
        return [AskPreview()]

    def _arrived(self, picture: Image) -> list[Command]:
        """The screen on screen drawn again over ``picture``; nothing if it is dropped."""
        self._on_its_way = False
        shown = self._shown
        if shown is None or not shown.preview or self._asked_in != self._stretch:
            return []
        self._picture = picture
        return [Draw(shown, picture)]
