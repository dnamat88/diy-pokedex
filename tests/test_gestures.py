"""GestureDetector: raw button edges in, Gestures out. Timing at both thresholds."""

from pokedex.gestures import GestureDetector, Hold, HoldProgress, LongHold, Press
from pokedex.ports import ButtonEdge

HOLD_S = 1.0
LONG_HOLD_S = 4.0


def detector(hold_s: float = HOLD_S, long_hold_s: float = LONG_HOLD_S) -> GestureDetector:
    return GestureDetector(hold_s=hold_s, long_hold_s=long_hold_s)


def push(down_at: float, up_at: float, gestures: GestureDetector | None = None) -> list:
    gestures = gestures or detector()
    gestures, down = gestures.edge(ButtonEdge(pressed=True, at=down_at))
    assert down == []
    _, up = gestures.edge(ButtonEdge(pressed=False, at=up_at))
    return up


def held_down(down_at: float) -> GestureDetector:
    gestures, _ = detector().edge(ButtonEdge(pressed=True, at=down_at))
    return gestures


def ticked(gestures: GestureDetector, now: float) -> list:
    return gestures.tick(now)[1]


# ---- Press threshold ----


def test_a_short_push_is_a_press() -> None:
    assert push(10.0, 10.2) == [Press()]


def test_released_just_before_the_hold_threshold_is_a_press() -> None:
    assert push(10.0, 10.0 + HOLD_S - 0.001) == [Press()]


def test_released_at_the_hold_threshold_is_a_hold() -> None:
    assert push(10.0, 10.0 + HOLD_S) == [Hold()]


def test_released_between_the_thresholds_is_a_hold() -> None:
    assert push(10.0, 12.5) == [Hold()]


# ---- Long hold threshold ----


def test_released_just_before_the_long_hold_threshold_is_a_hold() -> None:
    assert push(10.0, 10.0 + LONG_HOLD_S - 0.001) == [Hold()]


def test_still_down_just_before_the_long_hold_threshold_is_not_yet_a_long_hold() -> None:
    assert LongHold() not in ticked(held_down(10.0), 10.0 + LONG_HOLD_S - 0.001)


def test_still_down_at_the_long_hold_threshold_is_a_long_hold() -> None:
    assert ticked(held_down(10.0), 10.0 + LONG_HOLD_S) == [LongHold()]


def test_the_long_hold_comes_once_and_its_release_gives_nothing() -> None:
    gestures, detected = held_down(10.0).tick(10.0 + LONG_HOLD_S)
    assert detected == [LongHold()]
    gestures, detected = gestures.tick(10.0 + LONG_HOLD_S + 0.05)
    assert detected == []
    gestures, detected = gestures.tick(30.0)
    assert detected == []
    _, detected = gestures.edge(ButtonEdge(pressed=False, at=31.0))
    assert detected == []


def test_released_past_the_threshold_with_no_tick_in_between_is_a_long_hold() -> None:
    assert push(10.0, 10.0 + LONG_HOLD_S) == [LongHold()]
    assert push(10.0, 20.0) == [LongHold()]


def test_the_next_push_after_a_long_hold_starts_afresh() -> None:
    gestures, _ = held_down(10.0).tick(10.0 + LONG_HOLD_S)
    gestures, _ = gestures.edge(ButtonEdge(pressed=False, at=15.0))
    assert push(20.0, 20.2, gestures) == [Press()]


def test_the_thresholds_come_from_the_caller() -> None:
    short = detector(hold_s=0.5, long_hold_s=2.0)
    assert push(10.0, 10.4, short) == [Press()]
    assert push(10.0, 10.6, short) == [Hold()]
    assert push(10.0, 12.0, short) == [LongHold()]


# ---- HoldProgress while the button is down ----


def test_no_progress_before_the_hold_threshold() -> None:
    assert ticked(held_down(10.0), 10.0 + HOLD_S - 0.001) == []


def test_progress_from_the_hold_threshold_with_the_time_held() -> None:
    gestures = held_down(10.0)
    assert ticked(gestures, 10.0 + HOLD_S) == [HoldProgress(HOLD_S, 0.0)]
    assert ticked(gestures, 12.5) == [HoldProgress(2.5, 0.5)]


def test_progress_does_not_change_the_detector() -> None:
    gestures = held_down(10.0)
    assert gestures.tick(12.5)[0] == gestures


def test_no_progress_from_the_long_hold_threshold() -> None:
    assert ticked(held_down(10.0), 10.0 + LONG_HOLD_S) == [LongHold()]


def test_no_progress_while_the_button_is_up() -> None:
    assert ticked(detector(), 10.0) == []
    gestures, _ = held_down(10.0).edge(ButtonEdge(pressed=False, at=11.5))
    assert ticked(gestures, 12.0) == []


# ---- odd edges ----


def test_a_release_without_a_push_does_nothing() -> None:
    _, gestures = detector().edge(ButtonEdge(pressed=False, at=10.0))
    assert gestures == []


def test_a_repeated_down_edge_keeps_the_first_one() -> None:
    gestures = held_down(10.0)
    gestures, _ = gestures.edge(ButtonEdge(pressed=True, at=10.9))
    _, detected = gestures.edge(ButtonEdge(pressed=False, at=11.5))
    assert detected == [Hold()]  # held 1.5 s from the first down edge


def test_each_push_is_timed_on_its_own() -> None:
    gestures = held_down(10.0)
    gestures, _ = gestures.edge(ButtonEdge(pressed=False, at=12.0))
    gestures, _ = gestures.edge(ButtonEdge(pressed=True, at=20.0))
    _, detected = gestures.edge(ButtonEdge(pressed=False, at=20.3))
    assert detected == [Press()]
