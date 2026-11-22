"""Device: every screen and Gesture policy, as one pure function.

``step(state, event) -> (state, effects)`` never reads a clock, touches
hardware or blocks. The runtime feeds it events and carries out the effects it
returns. Ported from the ``ScreenModel`` reducer of the screen-states prototype
(branch ``prototype/screen-states``). This slice covers Starting up, Idle, the
Scan in progress, the Card, No match and Scan failure, the Hold that
switches the Active Language, and the Long hold that starts Shutdown.

Device keeps the time of the last ``Tick``, so a No match or Scan failure
message knows when to give way to Idle, the Language toast when to go, and
"Turning off…" when to give way to black and ``PowerOff``.

Shutdown is one way: once it has started, Device ignores every other event.

Every effect that starts work carries an id, and its reply events echo it. A
reply whose id is not the one Device is waiting for is dropped.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from pokedex.dex import Entry
from pokedex.gestures import Hold, HoldProgress, LongHold, Press
from pokedex.language import Language, next_language
from pokedex.recognition import Cause
from pokedex.screens import (
    Card,
    HoldOverlay,
    Idle,
    LanguageToast,
    Message,
    NoMatchMessage,
    Off,
    Overlay,
    ScanFailureMessage,
    ScanInProgress,
    ScanStep,
    ScreenState,
    ShuttingDown,
    StartingUp,
)

# ---- events (the runtime posts these) ----


@dataclass(frozen=True)
class Tick:
    """Posted about every 50 ms with the Clock time."""

    now: float


@dataclass(frozen=True)
class CameraReady:
    """The camera finished starting and can take a Frame."""


@dataclass(frozen=True)
class Captured:
    """The Scan ``scan_id`` took its Frame; Recognition has started."""

    scan_id: int


@dataclass(frozen=True)
class Recognised:
    """The Scan ``scan_id`` finished: the Entry in every Language, or None for no Match.

    ``uncertain`` marks an Uncertain match: its Confidence is below the threshold.
    """

    scan_id: int
    entries: Mapping[Language, Entry] | None
    uncertain: bool = False


@dataclass(frozen=True)
class ScanFailed:
    """The Scan ``scan_id`` could not complete, because of ``cause``."""

    scan_id: int
    cause: Cause


type Event = (
    Tick | CameraReady | Press | Hold | LongHold | HoldProgress | Captured | Recognised | ScanFailed
)


# ---- effects (the runtime carries these out) ----


@dataclass(frozen=True)
class Render:
    screen: ScreenState
    language: Language
    overlay: Overlay | None = None


@dataclass(frozen=True)
class StartCamera:
    """Start the camera in a worker; it replies with ``CameraReady``."""


@dataclass(frozen=True)
class StartScan:
    """Capture and recognise in a worker.

    It replies with ``Captured``, then ``Recognised``; or with ``ScanFailed`` at any point.
    """

    scan_id: int


@dataclass(frozen=True)
class PowerOff:
    """Shut the device down, through the Power port. The last effect Device ever gives."""


type Effect = Render | StartCamera | StartScan | PowerOff


# ---- state ----


@dataclass(frozen=True)
class State:
    screen: ScreenState
    language: Language
    now: float  # Clock time of the last Tick (or of boot, before the first)
    message_timeout_s: float  # how long No match and Scan failure stay on screen
    toast_s: float  # how long the Language toast stays on screen
    turning_off_s: float  # how long "Turning off…" stays on screen before black and PowerOff
    scan_id: int = 0  # the most recent Scan; replies for any other are dropped
    message_until: float = 0.0  # when the message on screen, if any, gives way to Idle
    # The Hold overlay is up (the button is down past the Press threshold), its bar this
    # full; None when it is not.
    hold_percent: int | None = None
    toast_until: float | None = None  # when the Language toast goes; None when there is none
    power_off_at: float = 0.0  # during Shutdown, when "Turning off…" gives way to black


def start(
    language: Language,
    *,
    now: float,
    message_timeout_s: float,
    toast_s: float,
    turning_off_s: float,
) -> tuple[State, list[Effect]]:
    """The state at boot, and the effects that get the device going."""
    state = State(
        screen=StartingUp(),
        language=language,
        now=now,
        message_timeout_s=message_timeout_s,
        toast_s=toast_s,
        turning_off_s=turning_off_s,
    )
    return state, [_render(state), StartCamera()]


def step(state: State, event: Event) -> tuple[State, list[Effect]]:
    match state.screen, event:
        case ShuttingDown(), Tick(now) if now >= state.power_off_at:
            new, effects = _show(state, Off())
            return new, [*effects, PowerOff()]
        case ShuttingDown() | Off(), _:
            return state, []
        case _, LongHold():
            state = replace(
                state,
                hold_percent=None,
                toast_until=None,
                power_off_at=state.now + state.turning_off_s,
            )
            return _show(state, ShuttingDown())
        case _, Tick(now):
            new = replace(state, now=now)
            if isinstance(new.screen, NoMatchMessage | ScanFailureMessage) and (
                now >= new.message_until
            ):
                new = replace(new, screen=Idle())
            if new.toast_until is not None and now >= new.toast_until:
                new = replace(new, toast_until=None)
            if _render(new) == _render(state):
                return new, []
            return new, [_render(new)]
        case StartingUp(), CameraReady():
            return _show(state, Idle())
        case StartingUp(), Hold() | HoldProgress():
            return state, []
        case _, HoldProgress(_, progress):
            new = replace(state, hold_percent=round(100 * progress))
            if _render(new) == _render(state):  # the bar has not moved
                return new, []
            return new, [_render(new)]
        case _, Hold():
            state = replace(
                state,
                language=next_language(state.language),
                hold_percent=None,
                toast_until=state.now + state.toast_s,
            )
            return state, [_render(state)]
        case Idle() | Card() | NoMatchMessage() | ScanFailureMessage(), Press():
            scan_id = state.scan_id + 1
            new, effects = _show(replace(state, scan_id=scan_id), ScanInProgress(ScanStep.CAPTURE))
            return new, [*effects, StartScan(scan_id)]
        case ScanInProgress(ScanStep.CAPTURE), Captured(scan_id) if scan_id == state.scan_id:
            return _show(state, ScanInProgress(ScanStep.RECOGNITION))
        case ScanInProgress(), Recognised(scan_id, entries, uncertain) if scan_id == state.scan_id:
            if entries is None:
                return _show_message(state, NoMatchMessage())
            return _show(state, Card(entries, uncertain=uncertain))
        case ScanInProgress(), ScanFailed(scan_id, cause) if scan_id == state.scan_id:
            return _show_message(state, ScanFailureMessage(cause))
        case _:
            return state, []


def _show_message(state: State, message: Message) -> tuple[State, list[Effect]]:
    until = state.now + state.message_timeout_s
    return _show(replace(state, message_until=until), message)


def _show(state: State, screen: ScreenState) -> tuple[State, list[Effect]]:
    new = replace(state, screen=screen)
    return new, [_render(new)]


def _render(state: State) -> Render:
    return Render(state.screen, state.language, _overlay(state))


def _overlay(state: State) -> Overlay | None:
    if state.hold_percent is not None:
        return HoldOverlay(next_language(state.language), state.hold_percent)
    if state.toast_until is not None:
        return LanguageToast()
    return None
