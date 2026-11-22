"""Device: every screen and Gesture policy, as one pure function.

``step(state, event) -> (state, effects)`` never reads a clock, touches
hardware or blocks. The runtime feeds it events and carries out the effects it
returns. Ported from the ``ScreenModel`` reducer of the screen-states prototype
(branch ``prototype/screen-states``). This slice covers Starting up and Idle.
"""

from dataclasses import dataclass, replace

from pokedex.language import Language
from pokedex.screens import Screen, ScreenState

# ---- events (the runtime posts these) ----


@dataclass(frozen=True)
class Tick:
    """Posted about every 50 ms with the Clock time."""

    now: float


@dataclass(frozen=True)
class CameraReady:
    """The camera finished starting and can take a Frame."""


type Event = Tick | CameraReady


# ---- effects (the runtime carries these out) ----


@dataclass(frozen=True)
class Render:
    screen: ScreenState
    language: Language


@dataclass(frozen=True)
class StartCamera:
    """Start the camera in a worker; it replies with ``CameraReady``."""


type Effect = Render | StartCamera


# ---- state ----


@dataclass(frozen=True)
class State:
    screen: Screen
    language: Language

    def screen_state(self) -> ScreenState:
        return ScreenState(self.screen)


def start(language: Language) -> tuple[State, list[Effect]]:
    """The state at boot, and the effects that get the device going."""
    state = State(screen=Screen.STARTING_UP, language=language)
    return state, [_render(state), StartCamera()]


def step(state: State, event: Event) -> tuple[State, list[Effect]]:
    match event:
        case CameraReady() if state.screen is Screen.STARTING_UP:
            new = replace(state, screen=Screen.IDLE)
            return new, [_render(new)]
        case _:
            return state, []


def _render(state: State) -> Render:
    return Render(state.screen_state(), state.language)
