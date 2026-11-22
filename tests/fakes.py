"""Fakes of the nine ports. Tests drive the app through these, never real hardware.

Fixtures are invented and code-generated: no Nintendo/TPC content, ever.
"""

import io
import threading
from collections.abc import Callable, Iterator
from typing import Any

from PIL import Image

from pokedex.ports import AudioChunk, ButtonEdge, Ports

WAIT_S = 5.0  # generous: only reached when a test is about to fail


class Gate:
    """Lets a test pause a fake in the middle of a call. Open unless the test closes it."""

    def __init__(self) -> None:
        self.reached = threading.Event()  # a call has arrived at the gate
        self._open = threading.Event()
        self._open.set()

    def close(self) -> None:
        self._open.clear()

    def open(self) -> None:
        self._open.set()

    def pass_through(self) -> None:
        self.reached.set()
        if not self._open.wait(WAIT_S):
            raise AssertionError("gate never opened")


class FakeCamera:
    """Starting blocks until the test calls ``report_ready()``, like a camera warming up.

    Close ``capturing`` to keep a Capture in progress. Set ``broken`` to make Captures raise it.
    """

    def __init__(self) -> None:
        self.starting = threading.Event()
        self._ready = threading.Event()
        self.capturing = Gate()
        self.captures = 0
        self.broken: Exception | None = None

    def report_ready(self) -> None:
        self._ready.set()

    def start(self) -> None:
        self.starting.set()
        self._ready.wait()

    def capture(self) -> bytes:
        self.captures += 1
        self.capturing.pass_through()
        if self.broken is not None:
            raise self.broken
        buffer = io.BytesIO()
        Image.new("RGB", (64, 48), "#4a7bd0").save(buffer, format="JPEG")
        return buffer.getvalue()


class FakeDisplay:
    """Records every image shown, so tests can assert what the screen showed and in what order."""

    def __init__(self) -> None:
        self.shown: list[Image.Image] = []
        self._changed = threading.Condition()

    def show(self, image: Image.Image) -> None:
        with self._changed:
            self.shown.append(image.copy())
            self._changed.notify_all()

    def wait_for(self, count: int) -> list[Image.Image]:
        """Block until at least ``count`` images have been shown; return them all."""
        with self._changed:
            if not self._changed.wait_for(lambda: len(self.shown) >= count, timeout=WAIT_S):
                raise AssertionError(f"display showed {len(self.shown)} image(s), expected {count}")
            return list(self.shown)


class FakeButton:
    def __init__(self) -> None:
        self._on_edge: Callable[[ButtonEdge], None] | None = None

    def listen(self, on_edge: Callable[[ButtonEdge], None]) -> None:
        self._on_edge = on_edge

    def edge(self, pressed: bool, at: float) -> None:
        assert self._on_edge is not None, "the app is not listening to the button"
        self._on_edge(ButtonEdge(pressed, at))


class FakeSpeaker:
    def __init__(self) -> None:
        self.played: list[AudioChunk] = []
        self.stops = 0

    def play(self, chunk: AudioChunk) -> None:
        self.played.append(chunk)

    def stop(self) -> None:
        self.stops += 1


class FakeSynth:
    """One chunk per sentence, tagged with its text, so tests can tell them apart."""

    def __init__(self) -> None:
        self.loaded: tuple[str, str | None] | None = None

    def load(self, model: str, speaker: str | None) -> None:
        self.loaded = (model, speaker)

    def synthesize(self, text: str) -> Iterator[AudioChunk]:
        for sentence in filter(None, (s.strip() for s in text.split("."))):
            yield AudioChunk(pcm=sentence.encode(), sample_rate=16000)


class FakeVision:
    """Replies with whatever the test scripted, in order.

    Close ``thinking`` to keep a Recognition in progress.
    """

    def __init__(self) -> None:
        self.replies: list[str | Exception] = []
        self.asked: list[tuple[bytes, str]] = []
        self.thinking = Gate()

    def ask(self, jpeg: bytes, prompt: str) -> str:
        self.asked.append((jpeg, prompt))
        self.thinking.pass_through()
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakePokeAPI:
    """Serves invented resources the test put in ``species_by_number`` and friends."""

    def __init__(self) -> None:
        self.species_by_number: dict[int, dict[str, Any]] = {}
        self.forms_by_name: dict[str, dict[str, Any]] = {}
        self.artwork_by_url: dict[str, bytes] = {}

    def species(self, dex_number: int) -> dict[str, Any]:
        return self.species_by_number[dex_number]

    def form(self, name: str) -> dict[str, Any]:
        return self.forms_by_name[name]

    def artwork(self, url: str) -> bytes:
        return self.artwork_by_url[url]


class FakeClock:
    """Time moves only when the test calls ``advance()``. ``sleep`` blocks until then."""

    def __init__(self, start: float = 1000.0) -> None:
        self._now = start
        self._moved = threading.Condition()
        self._wake_at: list[float] = []  # one entry per thread asleep
        self._sleeps = 0  # how many times a thread has gone to sleep

    def now(self) -> float:
        with self._moved:
            return self._now

    def sleep(self, seconds: float) -> None:
        with self._moved:
            until = self._now + seconds
            self._wake_at.append(until)
            self._sleeps += 1
            self._moved.notify_all()
            self._moved.wait_for(lambda: self._now >= until)
            self._wake_at.remove(until)

    def wait_for_sleeper(self) -> None:
        """Block until some thread (the ticker) is asleep, so ``advance`` will wake it."""
        with self._moved:
            if not self._moved.wait_for(lambda: bool(self._wake_at), timeout=WAIT_S):
                raise AssertionError("no thread ever went to sleep")

    def advance(self, seconds: float) -> None:
        """Move time on. If that wakes a sleeping thread (the ticker), wait until it sleeps
        again, so whatever it does on waking (posting a Tick) has happened on return."""
        with self._moved:
            sleeps = self._sleeps
            self._now += seconds
            wakes = any(until <= self._now for until in self._wake_at)
            self._moved.notify_all()
            if wakes and not self._moved.wait_for(lambda: self._sleeps > sleeps, timeout=WAIT_S):
                raise AssertionError("the woken thread never went back to sleep")


class FakePower:
    """Counts the calls, so a test can check Shutdown asks exactly once."""

    def __init__(self) -> None:
        self.poweroffs = 0
        self._called = threading.Event()

    def poweroff(self) -> None:
        self.poweroffs += 1
        self._called.set()

    def wait_for_poweroff(self) -> None:
        if not self._called.wait(WAIT_S):
            raise AssertionError("poweroff was never called")


class FakePorts:
    """All nine fakes, with typed access for tests and ``ports()`` for the app."""

    def __init__(self) -> None:
        self.camera = FakeCamera()
        self.display = FakeDisplay()
        self.button = FakeButton()
        self.speaker = FakeSpeaker()
        self.synth = FakeSynth()
        self.vision = FakeVision()
        self.pokeapi = FakePokeAPI()
        self.clock = FakeClock()
        self.power = FakePower()

    def ports(self) -> Ports:
        return Ports(
            camera=self.camera,
            display=self.display,
            button=self.button,
            speaker=self.speaker,
            synth=self.synth,
            vision=self.vision,
            pokeapi=self.pokeapi,
            clock=self.clock,
            power=self.power,
        )
