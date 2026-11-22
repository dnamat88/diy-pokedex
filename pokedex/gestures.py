"""GestureDetector: turns raw button edges into Gestures.

Pure: it never reads a clock, it compares the timestamps on the edges. Device
never sees raw edges, only the Gestures this module produces. The threshold is
a parameter (from config), to be tuned on the device.

This slice detects the Press. Hold and Long hold come later.
"""

from dataclasses import dataclass, replace

from pokedex.ports import ButtonEdge


@dataclass(frozen=True)
class Press:
    """A short push of the button, released before the Hold threshold."""


type Gesture = Press


@dataclass(frozen=True)
class GestureDetector:
    hold_s: float  # released before this: Press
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
        return up, [Press()] if held < self.hold_s else []
