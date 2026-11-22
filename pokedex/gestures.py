"""GestureDetector: turns raw button edges into Gestures.

Pure: it never reads a clock. It compares the timestamps on the edges, and the
runtime passes it the time of each Tick so it can report a push still in
progress. Device never sees raw edges, only the Gestures this module produces.
The thresholds are parameters (from config), to be tuned on the device.

    push                                    Gesture
    released before hold_s                  Press
    released from hold_s, before long_hold_s  Hold
    reaching long_hold_s, still down        Long hold (once; the release gives nothing)

While the button is down past ``hold_s``, every Tick gives a ``HoldProgress``.
The first Tick at or past ``long_hold_s`` gives the ``LongHold``. If no Tick
came in time, the release does, since the push did reach the threshold.
"""

from dataclasses import dataclass, replace

from pokedex.ports import ButtonEdge


@dataclass(frozen=True)
class Press:
    """A short push of the button, released before the Hold threshold."""


@dataclass(frozen=True)
class Hold:
    """A push released between the Hold and Long hold thresholds."""


@dataclass(frozen=True)
class LongHold:
    """A push that reached the Long hold threshold. Given once, while still down."""


@dataclass(frozen=True)
class HoldProgress:
    """The button is still down, ``t`` seconds after it went down, past the Hold threshold.

    ``progress`` runs from 0.0 at the Hold threshold to 1.0 at the Long hold threshold.
    """

    t: float
    progress: float


type Gesture = Press | Hold | LongHold | HoldProgress


@dataclass(frozen=True)
class GestureDetector:
    hold_s: float  # released before this: Press
    long_hold_s: float  # released before this (and after hold_s): Hold; reached: Long hold
    down_at: float | None = None  # when the current push started; None while the button is up
    long_held: bool = False  # the current push already gave its LongHold

    def edge(self, edge: ButtonEdge) -> tuple["GestureDetector", list[Gesture]]:
        if edge.pressed:
            if self.down_at is not None:  # a bounce or a missed release: keep the first
                return self, []
            return replace(self, down_at=edge.at), []
        if self.down_at is None:  # a release without a push
            return self, []
        held = edge.at - self.down_at
        up = replace(self, down_at=None, long_held=False)
        if self.long_held:
            return up, []
        if held < self.hold_s:
            return up, [Press()]
        if held < self.long_hold_s:
            return up, [Hold()]
        return up, [LongHold()]  # reached the threshold between two Ticks

    def tick(self, now: float) -> tuple["GestureDetector", list[Gesture]]:
        """What a push still in progress at Clock time ``now`` amounts to so far."""
        if self.down_at is None or self.long_held:
            return self, []
        held = now - self.down_at
        if held >= self.long_hold_s:
            return replace(self, long_held=True), [LongHold()]
        if held >= self.hold_s:
            progress = (held - self.hold_s) / (self.long_hold_s - self.hold_s)
            return self, [HoldProgress(held, progress)]
        return self, []
