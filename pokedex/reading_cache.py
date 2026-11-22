"""Reading cache: the audio of completed Readings, so a repeat Reading starts at once.

One WAV file (16-bit PCM, mono, at the Voice's rate) per Reading, named by
``key()``, in ``readings/`` in the data directory. It is apart from the Dex and
disposable: deleting files or the whole directory, even while the app runs,
only means the next Reading of each text is synthesised again.

A Reading is written as it plays, to a part file that becomes the cached file
only if the Reading completes. A hit touches the file's mtime, so mtime is
"last played". After a write that takes the directory over the cap, the least
recently played files are evicted; the file just written is always kept.

The cache never fails a Reading: a disk problem is logged and the Reading just
goes uncached.
"""

import hashlib
import itertools
import logging
import os
import wave
from pathlib import Path
from typing import Final

from pokedex.config import VoiceConfig
from pokedex.ports import AudioChunk

log = logging.getLogger(__name__)

READINGS_DIR: Final = "readings"  # in the data directory, next to the Dex
_WAV: Final = ".wav"
_PART: Final = ".part"
_SAMPLE_WIDTH: Final = 2  # bytes: 16-bit PCM


def key(text: str, voice: VoiceConfig) -> str:
    """The cache key: ``sha256`` of the Description text, Voice model name and speaker id."""
    parts = (text, voice.model, voice.speaker or "")
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


class ReadingCache:
    def __init__(self, directory: Path, cap_bytes: int) -> None:
        self._dir = directory
        self._cap = cap_bytes
        self._writes = itertools.count(1)  # makes each part file name unique, across threads
        for part in self._files(_PART):  # left by a power loss mid-Reading
            part.unlink(missing_ok=True)

    def get(self, cache_key: str) -> AudioChunk | None:
        """The whole cached Reading as one chunk, or None. A hit counts as just played."""
        path = self._dir / f"{cache_key}{_WAV}"
        try:
            with wave.open(str(path), "rb") as wav:
                chunk = AudioChunk(wav.readframes(wav.getnframes()), wav.getframerate())
            os.utime(path)
        except FileNotFoundError:
            return None
        except (OSError, EOFError, wave.Error):
            log.warning("Reading cache: %s is damaged; removed", path.name, exc_info=True)
            path.unlink(missing_ok=True)
            return None
        return chunk

    def writer(self, cache_key: str) -> "CacheWriter":
        """A writer for one first Reading; call ``keep()`` if it completes, else ``discard()``."""
        return CacheWriter(self, cache_key, f"{cache_key}.{next(self._writes)}{_PART}")

    def _files(self, suffix: str) -> list[Path]:
        try:
            return [p for p in self._dir.iterdir() if p.name.endswith(suffix)]
        except FileNotFoundError:
            return []

    def _evict(self, kept: Path) -> None:
        """Remove least recently played files until the cache is under the cap."""
        sized: list[tuple[float, int, Path]] = []
        for path in self._files(_WAV):
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            sized.append((stat.st_mtime, stat.st_size, path))
        total = sum(size for _, size, _ in sized)
        for _, size, path in sorted(sized, key=lambda t: t[0]):
            if total <= self._cap:
                break
            if path == kept:
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.warning("Reading cache: cannot evict %s", path.name, exc_info=True)
                continue
            total -= size
            log.info("Reading cache: evicted %s", path.name)


class CacheWriter:
    """Writes one Reading's audio as it plays. Never raises: a disk problem ends the write."""

    def __init__(self, cache: ReadingCache, cache_key: str, part_name: str) -> None:
        self._cache = cache
        self._final = cache._dir / f"{cache_key}{_WAV}"
        self._part = cache._dir / part_name
        self._wav: wave.Wave_write | None = None
        self._rate: int | None = None
        self._failed = False
        self._kept = False

    def add(self, chunk: AudioChunk) -> None:
        if self._failed:
            return
        try:
            if self._wav is None:
                self._part.parent.mkdir(parents=True, exist_ok=True)
                self._wav = wave.open(str(self._part), "wb")
                self._wav.setnchannels(1)
                self._wav.setsampwidth(_SAMPLE_WIDTH)
                self._wav.setframerate(chunk.sample_rate)
                self._rate = chunk.sample_rate
            if chunk.sample_rate != self._rate:
                raise ValueError(f"sample rate changed from {self._rate} to {chunk.sample_rate}")
            self._wav.writeframes(chunk.pcm)
        except (OSError, ValueError, wave.Error):
            log.warning("Reading cache: cannot write %s", self._final.name, exc_info=True)
            self._fail()

    def keep(self) -> None:
        """The Reading completed: it becomes the cached file, then evict over the cap."""
        if self._failed or self._wav is None:
            self.discard()
            return
        try:
            self._wav.close()
            self._wav = None
            os.replace(self._part, self._final)
        except OSError:
            log.warning("Reading cache: cannot keep %s", self._final.name, exc_info=True)
            self._fail()
            return
        self._kept = True
        self._cache._evict(self._final)

    def discard(self) -> None:
        """The Reading was stopped or failed: nothing of it stays. Does nothing once kept."""
        if not self._kept:
            self._fail()

    def _fail(self) -> None:
        self._failed = True
        if self._wav is not None:
            try:
                self._wav.close()
            except (OSError, wave.Error):
                pass
            self._wav = None
        self._part.unlink(missing_ok=True)
