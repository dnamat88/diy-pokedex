"""GestureDetector: raw button edges in, Gestures out. Timing at the threshold."""

from pokedex.gestures import GestureDetector, Press
from pokedex.ports import ButtonEdge

HOLD_S = 1.0


def push(down_at: float, up_at: float, detector: GestureDetector | None = None) -> list:
    detector = detector or GestureDetector(hold_s=HOLD_S)
    detector, down = detector.edge(ButtonEdge(pressed=True, at=down_at))
    assert down == []
    _, up = detector.edge(ButtonEdge(pressed=False, at=up_at))
    return up


def test_a_short_push_is_a_press() -> None:
    assert push(10.0, 10.2) == [Press()]


def test_released_just_before_the_threshold_is_a_press() -> None:
    assert push(10.0, 10.0 + HOLD_S - 0.001) == [Press()]


def test_released_at_the_threshold_is_not_a_press() -> None:
    assert push(10.0, 10.0 + HOLD_S) == []


def test_released_after_the_threshold_is_not_a_press() -> None:
    assert push(10.0, 12.5) == []


def test_the_threshold_comes_from_the_caller() -> None:
    assert push(10.0, 10.4, GestureDetector(hold_s=0.5)) == [Press()]
    assert push(10.0, 10.6, GestureDetector(hold_s=0.5)) == []


def test_a_release_without_a_push_does_nothing() -> None:
    _, gestures = GestureDetector(hold_s=HOLD_S).edge(ButtonEdge(pressed=False, at=10.0))
    assert gestures == []


def test_a_repeated_down_edge_keeps_the_first_one() -> None:
    detector = GestureDetector(hold_s=HOLD_S)
    detector, _ = detector.edge(ButtonEdge(pressed=True, at=10.0))
    detector, _ = detector.edge(ButtonEdge(pressed=True, at=10.9))
    _, gestures = detector.edge(ButtonEdge(pressed=False, at=11.5))
    assert gestures == []  # held 1.5 s from the first down edge


def test_each_push_is_timed_on_its_own() -> None:
    detector = GestureDetector(hold_s=HOLD_S)
    detector, _ = detector.edge(ButtonEdge(pressed=True, at=10.0))
    detector, _ = detector.edge(ButtonEdge(pressed=False, at=12.0))
    detector, _ = detector.edge(ButtonEdge(pressed=True, at=20.0))
    _, gestures = detector.edge(ButtonEdge(pressed=False, at=20.3))
    assert gestures == [Press()]
