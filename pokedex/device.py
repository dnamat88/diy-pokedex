"""Device: every screen and Gesture policy, as one pure function.

``step(state, event) -> (state, effects)`` never reads a clock, touches
hardware or blocks. The runtime feeds it events and carries out the effects it
returns. Ported from the ``ScreenModel`` reducer of the screen-states prototype
(branch ``prototype/screen-states``). This slice covers Starting up, Idle, the
Scan in progress, the Card with its Reading, No match and Scan failure, the
Hold that switches the Active Language, and the Long hold that starts Shutdown.

Device asks for the Active Language's Voice at boot and starts a Reading as
soon as a Card is on screen, without waiting for the Voice: the Narrator
decides when the Reading can play. Device only follows what the Narrator
reports, to show "…" in the chip while a Voice loads and the Reading state in
the Card's footer. A Hold asks for the new Language's Voice; with a Card on
screen it also stops the Reading, if any, and reads the Card again in the new
Language.

Device keeps the time of the last ``Tick``, so a No match or Scan failure
message knows when to give way to Idle (No match sooner: the child can already
aim again under it), the Language toast when to go, and
"Turning off…" when to give way to black and ``PowerOff``.

A Press on a Card, during its Reading or after, goes back to Idle and its
Preview: scanning again at once would capture the same Subject. A Press on No
match scans again, as the Preview already shows under it.

Device also decides when the Preview shows: on Idle and No match with no
Overlay, so after a No match the child sees at once what to aim at, and a Press
there tries again; never while a Scan, a Card, its Reading or a Scan failure is
on screen. Each
``Render`` says so; the Preview pictures themselves never pass through Device
(see ``app.py``).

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


@dataclass(frozen=True)
class VoiceLoading:
    """The Narrator started loading the Voice for ``language``."""

    language: Language


@dataclass(frozen=True)
class VoiceReady:
    """The Voice for ``language`` is loaded."""

    language: Language


@dataclass(frozen=True)
class ReadingFinished:
    """The Reading ``reading_id`` is over: played to the end, or ``stopped`` before it."""

    reading_id: int
    stopped: bool


type Event = (
    Tick
    | CameraReady
    | Press
    | Hold
    | LongHold
    | HoldProgress
    | Captured
    | Recognised
    | ScanFailed
    | VoiceLoading
    | VoiceReady
    | ReadingFinished
)


# ---- effects (the runtime carries these out) ----


@dataclass(frozen=True)
class Render:
    screen: ScreenState
    language: Language
    overlay: Overlay | None = None
    voice_loading: bool = False  # "…" in the chip
    preview: bool = False  # the Preview shows under this screen until the next Render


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
class LoadVoice:
    """Load the Voice for ``language`` in the background, through the Narrator."""

    language: Language


@dataclass(frozen=True)
class StartReading:
    """Read ``entry``'s Description aloud; the Narrator replies with ``ReadingFinished``."""

    reading_id: int
    entry: Entry
    language: Language


@dataclass(frozen=True)
class StopReading:
    """Stop the Reading in progress at once."""


@dataclass(frozen=True)
class PowerOff:
    """Shut the device down, through the Power port. The last effect Device ever gives."""


type Effect = Render | StartCamera | StartScan | LoadVoice | StartReading | StopReading | PowerOff


# ---- state ----


@dataclass(frozen=True)
class State:
    screen: ScreenState
    language: Language
    now: float  # Clock time of the last Tick (or of boot, before the first)
    message_timeout_s: float  # how long a Scan failure stays on screen
    no_match_s: float  # how long No match stays on screen
    toast_s: float  # how long the Language toast stays on screen
    turning_off_s: float  # how long "Turning off…" stays on screen before black and PowerOff
    scan_id: int = 0  # the most recent Scan; replies for any other are dropped
    message_until: float = 0.0  # when the message on screen, if any, gives way to Idle
    # The Hold overlay is up (the button is down past the Press threshold), its bar this
    # full; None when it is not.
    hold_percent: int | None = None
    toast_until: float | None = None  # when the Language toast goes; None when there is none
    power_off_at: float = 0.0  # during Shutdown, when "Turning off…" gives way to black
    voice_loading: bool = False  # the Narrator is loading a Voice
    reading_id: int = 0  # the most recent Reading; a ReadingFinished for any other is dropped


def start(
    language: Language,
    *,
    now: float,
    message_timeout_s: float,
    no_match_s: float,
    toast_s: float,
    turning_off_s: float,
) -> tuple[State, list[Effect]]:
    """The state at boot, and the effects that get the device going."""
    state = State(
        screen=StartingUp(),
        language=language,
        now=now,
        message_timeout_s=message_timeout_s,
        no_match_s=no_match_s,
        toast_s=toast_s,
        turning_off_s=turning_off_s,
        voice_loading=True,  # asked for just below
    )
    return state, [_render(state), StartCamera(), LoadVoice(language)]


def step(state: State, event: Event) -> tuple[State, list[Effect]]:
    match state.screen, event:
        case ShuttingDown(), Tick(now) if now >= state.power_off_at:
            new, effects = _show(state, Off())
            return new, [*effects, PowerOff()]
        case ShuttingDown() | Off(), _:
            return state, []
        case _, LongHold():
            stop = _stop_reading(state)
            state = replace(
                state,
                hold_percent=None,
                toast_until=None,
                power_off_at=state.now + state.turning_off_s,
            )
            new, effects = _show(state, ShuttingDown())
            return new, [*stop, *effects]
        case _, Tick(now):
            new = replace(state, now=now)
            if isinstance(new.screen, NoMatchMessage | ScanFailureMessage) and (
                now >= new.message_until
            ):
                new = replace(new, screen=Idle())
            if new.toast_until is not None and now >= new.toast_until:
                new = replace(new, toast_until=None)
            return _rerender(state, new)
        case _, VoiceLoading() | VoiceReady():
            return _rerender(state, replace(state, voice_loading=isinstance(event, VoiceLoading)))
        case Card(reading=True) as card, ReadingFinished(reading_id) if (
            reading_id == state.reading_id
        ):
            return _show(state, replace(card, reading=False))
        case StartingUp(), CameraReady():
            return _show(state, Idle())
        case StartingUp(), Hold() | HoldProgress():
            return state, []
        case _, HoldProgress(_, progress):
            # Redrawn only when the bar moves.
            return _rerender(state, replace(state, hold_percent=round(100 * progress)))
        case _, Hold():
            stop = _stop_reading(state)
            language = next_language(state.language)
            state = replace(
                state,
                language=language,
                hold_percent=None,
                toast_until=state.now + state.toast_s,
            )
            match state.screen:
                case Card(entries) as card:
                    # Read the Card again in the new Language, so a child can compare.
                    reading_id = state.reading_id + 1
                    new, effects = _show(
                        replace(state, reading_id=reading_id), replace(card, reading=True)
                    )
                    read = StartReading(reading_id, entries[language], language)
                    return new, [*stop, *effects, LoadVoice(language), read]
                case _:
                    return state, [*stop, _render(state), LoadVoice(language)]
        case Card(), Press():
            # Back to the Preview to aim again, rather than scanning the same Subject.
            new, effects = _show(state, Idle())
            return new, [*_stop_reading(state), *effects]
        case Idle() | NoMatchMessage() | ScanFailureMessage(), Press():
            stop = _stop_reading(state)
            scan_id = state.scan_id + 1
            new, effects = _show(replace(state, scan_id=scan_id), ScanInProgress(ScanStep.CAPTURE))
            return new, [*stop, *effects, StartScan(scan_id)]
        case ScanInProgress(ScanStep.CAPTURE), Captured(scan_id) if scan_id == state.scan_id:
            return _show(state, ScanInProgress(ScanStep.RECOGNITION))
        case ScanInProgress(), Recognised(scan_id, entries, uncertain) if scan_id == state.scan_id:
            if entries is None:
                return _show_message(state, NoMatchMessage())
            reading_id = state.reading_id + 1
            new, effects = _show(
                replace(state, reading_id=reading_id), Card(entries, uncertain, reading=True)
            )
            read = StartReading(reading_id, entries[state.language], state.language)
            return new, [*effects, read]
        case ScanInProgress(), ScanFailed(scan_id, cause) if scan_id == state.scan_id:
            return _show_message(state, ScanFailureMessage(cause))
        case _:
            return state, []


def _stop_reading(state: State) -> list[Effect]:
    """``StopReading`` if a Reading is in progress, to go before leaving its Card."""
    match state.screen:
        case Card(reading=True):
            return [StopReading()]
        case _:
            return []


def _rerender(old: State, new: State) -> tuple[State, list[Effect]]:
    """Move to ``new``, redrawing only if the screen would look different."""
    if _render(new) == _render(old):
        return new, []
    return new, [_render(new)]


def _show_message(state: State, message: Message) -> tuple[State, list[Effect]]:
    seconds = state.no_match_s if isinstance(message, NoMatchMessage) else state.message_timeout_s
    until = state.now + seconds
    return _show(replace(state, message_until=until), message)


def _show(state: State, screen: ScreenState) -> tuple[State, list[Effect]]:
    new = replace(state, screen=screen)
    return new, [_render(new)]


def _render(state: State) -> Render:
    overlay = _overlay(state)
    preview = isinstance(state.screen, Idle | NoMatchMessage) and overlay is None
    return Render(state.screen, state.language, overlay, state.voice_loading, preview)


def _overlay(state: State) -> Overlay | None:
    if state.hold_percent is not None:
        return HoldOverlay(next_language(state.language), state.hold_percent)
    if state.toast_until is not None:
        return LanguageToast()
    return None
