"""Device: every screen and Gesture policy, as one pure function.

``step(state, event) -> (state, effects)`` never reads a clock, touches
hardware or blocks. The runtime feeds it events and carries out the effects it
returns. Ported from the ``ScreenModel`` reducer of the screen-states prototype
(branch ``prototype/screen-states``). This slice covers Starting up, Idle, the
Scan in progress and the Card.

Every effect that starts work carries an id, and its reply events echo it. A
reply whose id is not the one Device is waiting for is dropped.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from pokedex.dex import Entry
from pokedex.gestures import Press
from pokedex.language import Language
from pokedex.screens import Card, Idle, ScanInProgress, ScanStep, ScreenState, StartingUp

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
    """The Scan ``scan_id`` finished: the Entry in every Language, or None for no Match."""

    scan_id: int
    entries: Mapping[Language, Entry] | None


type Event = Tick | CameraReady | Press | Captured | Recognised


# ---- effects (the runtime carries these out) ----


@dataclass(frozen=True)
class Render:
    screen: ScreenState
    language: Language


@dataclass(frozen=True)
class StartCamera:
    """Start the camera in a worker; it replies with ``CameraReady``."""


@dataclass(frozen=True)
class StartScan:
    """Capture and recognise in a worker; it replies with ``Captured``, then ``Recognised``."""

    scan_id: int


type Effect = Render | StartCamera | StartScan


# ---- state ----


@dataclass(frozen=True)
class State:
    screen: ScreenState
    language: Language
    scan_id: int = 0  # the most recent Scan; replies for any other are dropped


def start(language: Language) -> tuple[State, list[Effect]]:
    """The state at boot, and the effects that get the device going."""
    state = State(screen=StartingUp(), language=language)
    return state, [_render(state), StartCamera()]


def step(state: State, event: Event) -> tuple[State, list[Effect]]:
    match state.screen, event:
        case StartingUp(), CameraReady():
            return _show(state, Idle())
        case Idle() | Card(), Press():
            scan_id = state.scan_id + 1
            new, effects = _show(replace(state, scan_id=scan_id), ScanInProgress(ScanStep.CAPTURE))
            return new, [*effects, StartScan(scan_id)]
        case ScanInProgress(ScanStep.CAPTURE), Captured(scan_id) if scan_id == state.scan_id:
            return _show(state, ScanInProgress(ScanStep.RECOGNITION))
        case ScanInProgress(), Recognised(scan_id, entries) if scan_id == state.scan_id:
            # No match gets its own screen in a later slice; until then, back to Idle.
            return _show(state, Card(entries) if entries is not None else Idle())
        case _:
            return state, []


def _show(state: State, screen: ScreenState) -> tuple[State, list[Effect]]:
    new = replace(state, screen=screen)
    return new, [_render(new)]


def _render(state: State) -> Render:
    return Render(state.screen, state.language)
