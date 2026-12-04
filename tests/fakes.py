"""Fakes of the nine ports, and of what setup uses (System, Downloader). No real hardware.

Fixtures are invented and code-generated: no Nintendo/TPC content, ever.
"""

import io
import queue
import shutil
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from PIL import Image

from pokedex.ports import AudioChunk, ButtonEdge, Ports
from pokedex.setup import Completed, DownloadProgress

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

    def is_open(self) -> bool:
        return self._open.is_set()

    def pass_through(self) -> None:
        self.reached.set()
        if not self._open.wait(WAIT_S):
            raise AssertionError("gate never opened")


class FakeCamera:
    """Starting blocks until the test calls ``report_ready()``, like a camera warming up.

    Close ``capturing`` to keep a Capture in progress. Set ``broken`` to make Captures raise it.
    A Capture returns ``frame``: a small code-generated JPEG unless the test sets another.

    A Preview picture is only taken when the test gives one: ``preview()`` blocks until
    ``give_preview()`` hands it a picture (returned) or an exception (raised).
    """

    def __init__(self) -> None:
        self.starting = threading.Event()
        self._ready = threading.Event()
        self.capturing = Gate()
        self.captures = 0
        self.broken: Exception | None = None
        buffer = io.BytesIO()
        Image.new("RGB", (64, 48), "#4a7bd0").save(buffer, format="JPEG")
        self.frame = buffer.getvalue()
        self.previews = 0  # how many times the app asked for a Preview picture
        self._pictures: queue.Queue[Image.Image | Exception] = queue.Queue()
        self._asked = threading.Condition()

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
        return self.frame

    def preview(self) -> Image.Image:
        with self._asked:
            self.previews += 1
            self._asked.notify_all()
        given = self._pictures.get()
        if isinstance(given, Exception):
            raise given
        return given

    def wait_for_previews(self, count: int) -> None:
        """Block until the app has asked for at least ``count`` Preview pictures."""
        with self._asked:
            if not self._asked.wait_for(lambda: self.previews >= count, timeout=WAIT_S):
                raise AssertionError(f"{self.previews} Preview picture(s) asked, expected {count}")

    def watch_previews_stay_at(self, count: int, seconds: float = 0.3) -> None:
        """Watch for ``seconds`` of real time and fail if the app asks for more than ``count``.

        Hold the fake Clock still meanwhile: an app that keeps the pace asks nothing more,
        however fast or slow the machine; one that doesn't is caught unless very slow."""
        with self._asked:
            if self._asked.wait_for(lambda: self.previews > count, timeout=seconds):
                raise AssertionError(f"{self.previews} Preview picture(s) asked, at most {count}")

    def give_preview(self, picture: Image.Image | Exception) -> None:
        """Answer the Preview request in progress (or the next one) with ``picture``."""
        self._pictures.put(picture)


class FakeDisplay:
    """Records every image shown, so tests can assert what the screen showed and in what order.

    Showing waits at ``drawing``, so a test can close it to play a slow panel.
    """

    def __init__(self) -> None:
        self.shown: list[Image.Image] = []
        self.drawing = Gate()
        self._changed = threading.Condition()

    def show(self, image: Image.Image) -> None:
        self.drawing.pass_through()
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


def wait_until(condition: Callable[[], bool], what: str) -> None:
    """Poll ``condition`` until it holds; for things a worker thread does with no signal."""
    deadline = time.monotonic() + WAIT_S
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"never happened: {what}")
        time.sleep(0.001)


def sentences(text: str) -> list[str]:
    """How FakeSynth splits a Description: one chunk per sentence ending in "."."""
    return [s.strip() for s in text.split(".") if s.strip()]


def _pcm(sentence: str) -> bytes:
    """FakeSynth's audio for a sentence: its text, padded to whole 16-bit samples."""
    pcm = sentence.encode()
    return pcm + b" " * (len(pcm) % 2)


def from_cache(text: str) -> str:
    """What FakeSpeaker records for a Reading played from the cache: one chunk, all sentences."""
    return b"".join(_pcm(s) for s in sentences(text)).decode().rstrip()


class FakeSpeaker:
    """Records the text of every chunk played (FakeSynth puts it in the PCM).

    Close ``playing`` to keep a chunk playing; ``stop()`` cuts it short, like the real one.
    """

    def __init__(self) -> None:
        self.played: list[str] = []
        self.stops = 0
        self.playing = Gate()
        self._changed = threading.Condition()
        self._cut = False

    def play(self, chunk: AudioChunk) -> None:
        with self._changed:
            self.played.append(chunk.pcm.decode().rstrip())
            self._cut = False
        self.playing.reached.set()
        with self._changed:
            if not self._changed.wait_for(lambda: self.playing.is_open() or self._cut, WAIT_S):
                raise AssertionError("a chunk played forever: gate never opened, no stop()")

    def stop(self) -> None:
        with self._changed:
            self.stops += 1
            self._cut = True
            self._changed.notify_all()

    def let_play(self) -> None:
        """Open ``playing`` and wake a chunk waiting at it."""
        self.playing.open()
        with self._changed:
            self._changed.notify_all()


class FakeSynth:
    """One chunk per sentence, carrying its text, so tests can tell them apart.

    Loading a Voice waits until the test opens ``loading``, like a Voice that takes
    seconds to load; ``boot_to_idle`` opens it. ``loads`` lists every Voice loaded, and
    ``made`` every sentence synthesised. Set ``broken`` to make synthesis raise it after
    the first sentence.
    """

    def __init__(self) -> None:
        self.loading = Gate()
        self.loading.close()
        self.loads: list[tuple[str, str | None]] = []
        self.made: list[str] = []
        self.broken: Exception | None = None
        self._busy = threading.Lock()  # held during each call: two at once is a bug

    def load(self, model: str, speaker: str | None) -> None:
        with self._alone():
            self.loading.pass_through()
            self.loads.append((model, speaker))

    def synthesize(self, text: str) -> Iterator[AudioChunk]:
        for i, sentence in enumerate(sentences(text)):
            with self._alone():
                if self.broken is not None and i > 0:
                    raise self.broken
                self.made.append(sentence)
            yield AudioChunk(pcm=_pcm(sentence), sample_rate=16000)

    @contextmanager
    def _alone(self) -> Iterator[None]:
        if not self._busy.acquire(blocking=False):
            raise AssertionError("the Synth was used by two threads at once")
        try:
            yield
        finally:
            self._busy.release()


class FakeVision:
    """Replies with whatever the test scripted, in order.

    ``asked`` holds each message's parts. Close ``thinking`` to keep a Recognition in progress.
    """

    def __init__(self) -> None:
        self.replies: list[str | Exception] = []
        self.asked: list[tuple[str | bytes, ...]] = []
        self.thinking = Gate()

    def ask(self, parts: Sequence[str | bytes]) -> str:
        self.asked.append(tuple(parts))
        self.thinking.pass_through()
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeEmbedder:
    """Gives each picture the embedding the test put in ``embeddings`` (else ``default``).

    ``embedded`` lists every picture asked for, in order. Set ``failure`` to raise it instead.
    """

    def __init__(self, default: Sequence[float] = (0.0, 0.0, 1.0)) -> None:
        self.embeddings: dict[bytes, Sequence[float]] = {}
        self.default = default
        self.embedded: list[bytes] = []
        self.failure: Exception | None = None
        self._lock = threading.Lock()

    def embed(self, jpeg: bytes) -> list[float]:
        with self._lock:
            self.embedded.append(jpeg)
        if self.failure is not None:
            raise self.failure
        return list(self.embeddings.get(jpeg, self.default))


class FakePokeAPI:
    """Serves invented resources the test put in ``resources`` and ``artworks``.

    ``requests`` lists every path and Artwork URL asked for, in order. Put a path or URL
    in ``drop_at`` to make that request fail like a dropped connection.
    """

    def __init__(self) -> None:
        self.resources: dict[str, dict[str, Any]] = {}
        self.artworks: dict[str, bytes] = {}
        self.requests: list[str] = []
        self.drop_at: str | None = None

    def resource(self, path: str) -> dict[str, Any]:
        self._request(path)
        return self.resources[path]

    def artwork(self, url: str) -> bytes:
        self._request(url)
        return self.artworks[url]

    def _request(self, what: str) -> None:
        self.requests.append(what)
        if what == self.drop_at:
            raise ConnectionResetError(f"connection dropped at {what}")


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
    """All ten fakes, with typed access for tests and ``ports()`` for the app.

    ``embedder`` is None, like a preset without one, until a test sets a ``FakeEmbedder``.
    """

    def __init__(self) -> None:
        self.camera = FakeCamera()
        self.display = FakeDisplay()
        self.button = FakeButton()
        self.speaker = FakeSpeaker()
        self.synth = FakeSynth()
        self.vision = FakeVision()
        self.embedder: FakeEmbedder | None = None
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
            embedder=self.embedder,
            pokeapi=self.pokeapi,
            clock=self.clock,
            power=self.power,
        )


class FakeSystem:
    """A Raspberry Pi as setup sees it: raspi-config interfaces, root files written through
    ``sudo tee``, systemd, groups, NetworkManager and Wi-Fi, the self-test and a boot id.

    ``commands`` lists every command run. Put a command name in ``missing`` to
    make it "not found". ``reboot()`` gives a new boot id. ``selftest`` is what
    the self-test command answers; ``crash_on_start`` makes the service fail
    right after it starts. ``power_save`` holds each Wi-Fi device and whether its
    power saving is on (empty: Ethernet only); ``network_manager_running`` False
    makes ``nmcli`` fail as it does when NetworkManager is stopped.
    """

    def __init__(self, *, spi: bool = False, camera: bool = False) -> None:
        self.interfaces = {"spi": spi, "camera": camera}
        self.commands: list[list[str]] = []
        self.missing: set[str] = set()
        self.boots = 1
        self.groups = {"cloner", "sudo", *GROUPS_ON_A_FRESH_PI}
        self.enabled = False
        self.active = False
        self.crash_on_start = False
        self.selftest = Completed(0, "✔ Startup: 1.20 s (budget 5 s)\nSelf-test: 7/7 ✔\n", "")
        self.selftest_while_active: list[bool] = []  # was the service up at each self-test?
        self.power_save = {"wlan0": True}  # Raspberry Pi OS leaves it on
        self.network_manager_running = True

    def run(self, argv: list[str], *, input: str | None = None) -> Completed:
        self.commands.append(argv)
        args = argv[1:] if argv[0] == "sudo" else argv
        if args[0] in self.missing:
            return Completed(127, "", f"sudo: {args[0]}: command not found")
        match args:
            case ["raspi-config", "nonint", action, *value]:
                kind, _, interface = action.partition("_")
                if kind == "get":
                    return Completed(0, "0\n" if self.interfaces[interface] else "1\n", "")
                self.interfaces[interface] = value == ["0"]
            case ["cp", "-n", source, target]:
                if not Path(target).exists():
                    shutil.copyfile(source, target)
            case ["tee", target]:
                Path(target).write_text(input or "")
                return Completed(0, input or "", "")
            case ["cat", target]:
                if not Path(target).exists():
                    return Completed(1, "", f"cat: {target}: No such file or directory")
                return Completed(0, Path(target).read_text(), "")
            case ["rm", "-f", target]:
                Path(target).unlink(missing_ok=True)
            case ["id", "-nG", "cloner"]:
                return Completed(0, " ".join(sorted(self.groups)) + "\n", "")
            case ["usermod", "-aG", groups, "cloner"]:
                self.groups.update(groups.split(","))
            case ["systemctl", "is-active", "pokedex.service"]:
                state = "active" if self.active else "failed" if self.crash_on_start else "inactive"
                return Completed(0 if self.active else 3, state + "\n", "")
            case ["systemctl", "is-enabled", "pokedex.service"]:
                state = "enabled" if self.enabled else "disabled"
                return Completed(0 if self.enabled else 1, state + "\n", "")
            case ["systemctl", "enable", "pokedex.service"]:
                self.enabled = True
            case ["systemctl", "disable", "--now", "pokedex.service"]:
                self.enabled = self.active = False
            case ["systemctl", "stop", "pokedex.service"]:
                self.active = False
            case ["systemctl", "restart", "pokedex.service"]:
                self.active = not self.crash_on_start
            case ["systemctl", "daemon-reload"]:
                pass
            case ["nmcli", "-t", "-f", "DEVICE,TYPE", "device"]:
                if not self.network_manager_running:
                    return Completed(8, "", "Error: NetworkManager is not running.\n")
                lines = [f"{device}:wifi" for device in self.power_save]
                lines += ["lo:loopback", "eth0:ethernet"]
                return Completed(0, "".join(line + "\n" for line in lines), "")
            case ["nmcli", "general", "reload", "conf"]:
                pass
            case ["iw", "dev", device, verb, "power_save", *value]:
                if device not in self.power_save:
                    return Completed(237, "", "command failed: No such device (-19)\n")
                if verb == "set":
                    self.power_save[device] = value == ["on"]
                    return Completed(0, "", "")
                state = "on" if self.power_save[device] else "off"
                return Completed(0, f"Power save: {state}\n", "")
            case ["-u", "cloner", "--", _, "-m", "pokedex", "--config", _, "selftest", *flags]:
                assert flags == ["--non-interactive"]
                self.selftest_while_active.append(self.active)
                return self.selftest
            case _:
                raise AssertionError(f"unexpected command {argv}")
        return Completed(0, "", "")

    def boot_id(self) -> str:
        return f"boot-{self.boots}"

    def user(self) -> str:
        return "cloner"

    def reboot(self) -> None:
        self.boots += 1

    def changes(self) -> list[list[str]]:
        """The commands that changed something (not the queries, nor the self-test)."""
        queries = ("cat", "id", "is-active", "is-enabled", "selftest", "get", "DEVICE,TYPE")
        return [
            c for c in self.commands if not any(a.startswith("get_") or a in queries for a in c)
        ]


# Raspberry Pi Imager puts the first user in these, among others.
GROUPS_ON_A_FRESH_PI = ("gpio", "spi", "video", "audio")


class FakeDownloader:
    """Serves the invented files the test put in ``files``, by URL.

    ``requests`` lists every URL asked for. Put a URL in ``drop_at`` to make it
    fail like a dropped connection.
    """

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.requests: list[str] = []
        self.drop_at: str | None = None

    def download(self, url: str, target: Path, on_progress: DownloadProgress | None) -> None:
        self.requests.append(url)
        if url == self.drop_at:
            target.write_bytes(b"half a file")
            raise ConnectionResetError(f"connection dropped at {url}")
        data = self.files[url]
        target.write_bytes(data)
        if on_progress:
            on_progress(len(data), len(data))


class StepClock:
    """A Clock whose ``sleep`` returns at once, moving time on: for code that runs to the
    end in one thread, such as setup and Prefetch."""

    def __init__(self, start: float = 1000.0) -> None:
        self._now = start
        self.slept: list[float] = []

    def now(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self._now += seconds
