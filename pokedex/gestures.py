"""GestureDetector: turns raw button edges into Gestures.

Pure: it never reads a clock. It compares the timestamps on the edges, and the
runtime passes it the time of each Tick so it can report a push still in
progress. Device never sees raw edges, only the Gestures this module produces.
The thresholds are parameters (from config), to be tuned on the device.

    released                         Gesture
    before hold_s                    Press
    from hold_s, before long_hold_s  Hold

While the button is down past ``hold_s``, every Tick gives a ``HoldProgress``.
Long hold (reaching ``long_hold_s``) comes later; for now a push that long
gives nothing.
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
class HoldProgress:
    """The button is still down, ``t`` seconds after it went down, past the Hold threshold."""

    t: float


type Gesture = Press | Hold | HoldProgress


@dataclass(frozen=True)
class GestureDetector:
    hold_s: float  # released before this: Press
    long_hold_s: float  # released before this (and after hold_s): Hold
    down_at: float | None = None  # when the current push started; None while the button is up

    def edge(self, edge: ButtonEdge) -> tuple["GestureDetector", list[Gesture]]:
        if edge.pressed:
            if self.down_at is not None:  # a bounce or a missed release: keep the first
                return self, []
            return replace(self, down_at=edge.at), []
        if self.down_at is None:  # a release without a push
            return self, []
        held = edge.at - self.down_at
        up = replace(self, down_at=None)
        if held < self.hold_s:
            return up, [Press()]
        if held < self.long_hold_s:
            return up, [Hold()]
        return up, []

    def tick(self, now: float) -> list[Gesture]:
        """What a push still in progress at Clock time ``now`` amounts to so far."""
        if self.down_at is None:
            return []
        held = now - self.down_at
        if self.hold_s <= held < self.long_hold_s:
            return [HoldProgress(held)]
        return []
