"""The runtime's queue: of Ticks queued back to back, only the last is handled."""

from pokedex.app import take
from pokedex.device import CameraReady, Tick
from pokedex.ports import ButtonEdge

PUSH = ButtonEdge(pressed=True, at=1.0)


def test_ticks_queued_back_to_back_are_taken_as_the_last_of_them() -> None:
    assert take([Tick(1.0), Tick(1.05), Tick(1.1), PUSH, Tick(1.15)]) == (
        Tick(1.1),
        [PUSH, Tick(1.15)],
    )


def test_every_other_item_is_taken_in_order() -> None:
    assert take([PUSH, CameraReady(), Tick(1.0)]) == (PUSH, [CameraReady(), Tick(1.0)])
    assert take([CameraReady(), Tick(1.0)]) == (CameraReady(), [Tick(1.0)])


def test_a_tick_alone_is_taken_as_it_is() -> None:
    assert take([Tick(1.0)]) == (Tick(1.0), [])
