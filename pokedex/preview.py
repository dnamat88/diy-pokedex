"""The Preview's pacing: when to ask the camera for a picture, and which pictures are drawn.

Pure bookkeeping for the main thread in ``app.py``: no threads, Clock or
hardware. The runtime tells it each screen it draws (``drawing``), asks on each
Tick and right after drawing a picture whether to ask the Preview worker for
one now (``ask``), and hands it each picture that arrives (``arrived``).

A picture is asked for only when the last screen drawn wants the Preview, no
picture is on its way and ``1 / preview_fps`` seconds have passed since it last
asked. So at most one picture is ever on its way. ``preview_fps`` of 0 or less
turns the Preview off: nothing is ever asked for.

The last picture drawn is kept, so a screen redrawn for another reason (a Voice
ready, a toast gone, No match giving way to Idle) is drawn over it rather than
flashing the plain background. A screen that does not want the Preview (an
Overlay aside) forgets it and ends the stretch: a picture asked for in an
earlier stretch, or arriving under such a screen, is dropped.
"""

from PIL.Image import Image

from pokedex.device import Render


class PreviewPacing:
    def __init__(self, preview_fps: float) -> None:
        self._period = 1 / preview_fps if preview_fps > 0 else None  # None: no Preview
        self._shown: Render | None = None  # the last screen drawn
        self._on_its_way = False
        self._next_at = 0.0  # Clock time before which the next picture is not asked for
        self._picture: Image | None = None  # the last one drawn, for redraws
        self._stretch = 0  # moves on each time the screen stops wanting the Preview
        self._asked_in = 0  # the stretch the picture on its way was asked for in

    @property
    def on(self) -> bool:
        """Whether the Preview runs at all (``preview_fps`` above 0)."""
        return self._period is not None

    def drawing(self, render: Render) -> Image | None:
        """``render`` is about to be drawn: the picture to draw under it, if any."""
        if not render.preview and render.overlay is None:
            self._stretch += 1
            self._picture = None
        self._shown = render
        return self._picture if render.preview else None

    def ask(self, now: float) -> bool:
        """Whether to ask the Preview worker for a picture now. True counts as asked."""
        if (
            self._period is None
            or self._shown is None
            or not self._shown.preview
            or self._on_its_way
            or now < self._next_at
        ):
            return False
        self._on_its_way = True
        self._asked_in = self._stretch
        self._next_at = now + self._period
        return True

    def arrived(self, picture: Image) -> Render | None:
        """A picture arrived: the screen to draw again over it, or None to drop it.

        Either way, ``ask`` right after, so the next one is asked for without
        waiting for a Tick.
        """
        self._on_its_way = False
        shown = self._shown
        if shown is None or not shown.preview or self._asked_in != self._stretch:
            return None
        self._picture = picture
        return shown
