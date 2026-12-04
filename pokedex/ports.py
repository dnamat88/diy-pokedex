"""The ten ports: everything the app needs from hardware, the network and time.

Each port is a ``typing.Protocol``. Real adapters live in ``pokedex.adapters``
and are thin, with no logic, because CI cannot test them. Tests use fakes from
``tests/fakes.py``. Nothing outside the adapters may import a Pi-only or heavy
library (ruff enforces this).
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from PIL.Image import Image


@dataclass(frozen=True)
class ButtonEdge:
    """The button went down (``pressed``) or up, at Clock time ``at``."""

    pressed: bool
    at: float


@dataclass(frozen=True)
class AudioChunk:
    """Mono 16-bit PCM audio, typically one sentence of a Reading."""

    pcm: bytes
    sample_rate: int


class Camera(Protocol):
    def start(self) -> None:
        """Get the camera ready for Captures. Blocks; called from a worker thread."""
        ...

    def capture(self) -> bytes:
        """Take one Frame and return it as JPEG bytes."""
        ...

    def preview(self) -> Image:
        """The next small picture of what the camera sees, for the Preview.

        An RGB image the size of the screens' glass (``screens.preview_size``).
        Blocks until the camera has one. May run while a Capture runs in another thread.
        """
        ...


class Display(Protocol):
    def show(self, image: Image) -> None:
        """Put a full-screen image on the display."""
        ...


class Button(Protocol):
    def listen(self, on_edge: Callable[[ButtonEdge], None]) -> None:
        """Call ``on_edge`` for every raw edge, from any thread, until the app exits."""
        ...


class Speaker(Protocol):
    def play(self, chunk: AudioChunk) -> None:
        """Play a chunk; blocks until it has played or ``stop()`` is called."""
        ...

    def stop(self) -> None:
        """Stop playback at once."""
        ...


class Synth(Protocol):
    def load(self, model: str, speaker: str | None) -> None:
        """Load a Voice, replacing the one in memory. Blocks."""
        ...

    def synthesize(self, text: str) -> Iterator[AudioChunk]:
        """Yield one audio chunk per sentence of ``text``."""
        ...


class VisionError(Exception):
    """The vision service gave no reply.

    ``status`` is the HTTP status of the error response, or None when no response
    arrived at all (no network, DNS, TLS, timeout). ``timed_out`` says the service
    took longer than the adapter waits.
    """

    def __init__(self, status: int | None, detail: str = "", *, timed_out: bool = False) -> None:
        super().__init__(f"HTTP {status}: {detail}" if status is not None else detail)
        self.status = status
        self.timed_out = timed_out


class Vision(Protocol):
    def ask(self, parts: Sequence[str | bytes]) -> str:
        """Send one message to the vision model; return its raw reply text.

        ``parts`` is the message in order: text (``str``) and pictures (JPEG
        ``bytes``), so a question can show several pictures, each with its caption.

        Raises ``VisionError`` when the service answers with an error or cannot be
        reached. A transport ``OSError`` may also escape; it means the same as
        ``VisionError(None)``.
        """
        ...


class Embedder(Protocol):
    def embed(self, jpeg: bytes) -> list[float]:
        """The embedding of a picture: numbers that are close for pictures that look alike.

        Every picture gets as many numbers, from the same model. Raises like ``Vision.ask``.
        """
        ...


class PokeAPI(Protocol):
    """PokeAPI REST (never GraphQL). Only Prefetch uses it, during setup.

    Errors (HTTP or transport) escape as ``OSError``: Prefetch stops, and a rerun resumes.
    """

    def resource(self, path: str) -> dict[str, Any]:
        """The JSON resource at ``path`` under the API root, e.g. ``"pokemon-species/42"``."""
        ...

    def artwork(self, url: str) -> bytes:
        """The image file at an Artwork URL taken from a ``pokemon`` resource."""
        ...


class Clock(Protocol):
    def now(self) -> float:
        """Monotonic seconds. Only the runtime reads the Clock; pure modules get Tick(now)."""
        ...

    def sleep(self, seconds: float) -> None:
        """Block the calling thread for ``seconds`` of Clock time."""
        ...


class Power(Protocol):
    def poweroff(self) -> None:
        """Shut the device down."""
        ...


@dataclass(frozen=True)
class Ports:
    camera: Camera
    display: Display
    button: Button
    speaker: Speaker
    synth: Synth
    vision: Vision
    embedder: Embedder | None  # None: the preset's provider has no embedding model
    pokeapi: PokeAPI
    clock: Clock
    power: Power
