"""Narrator: reads Descriptions aloud, hiding Voice loading and how a Reading plays.

``load``, ``read`` and ``stop`` are called from the main thread and never
block. The Narrator answers with events through ``post``: ``VoiceLoading`` and
``VoiceReady`` around each Voice load, and exactly one ``ReadingFinished`` for
every Reading started.

Two kinds of thread do the work:

- One Synth worker, the only thread that touches the Synth. It serves one
  request at a time, so only one Voice is ever in memory: load the Voice a
  request needs (if it is not the one loaded), then synthesise. When several
  loads are asked for while it is busy, only the last one is served; a load
  already started is never interrupted.
- One player per Reading, the only thread that plays that Reading's audio. The
  Synth worker hands it one sentence at a time, so the next sentence is being
  synthesised while the current one plays.

A Reading heard before plays from the Reading cache, in one go, without
waiting for its Voice (which is still loaded, for the next Reading that is not
cached). A first Reading is written to the cache as it plays and kept there
only if it completes.

``stop()`` stops the Speaker at once; the sentence being synthesised is thrown
away and no further sentence is made or played. A Reading that fails (in the
Synth or the Speaker) is logged and ends as stopped.
"""

import logging
import queue
import threading
from collections.abc import Callable, Mapping
from typing import Final

from pokedex.config import VoiceConfig
from pokedex.device import Event, ReadingFinished, VoiceLoading, VoiceReady
from pokedex.dex import Entry
from pokedex.language import Language
from pokedex.ports import AudioChunk, Speaker, Synth
from pokedex.reading_cache import ReadingCache, key

log = logging.getLogger(__name__)

# What the Synth worker puts after the last sentence of a Reading: all played, or it failed.
_END: Final = "end"
_FAILED: Final = "failed"


class _Reading:
    def __init__(self, reading_id: int, text: str, language: Language, cache_key: str) -> None:
        self.id = reading_id
        self.text = text
        self.language = language
        self.cache_key = cache_key
        self.sentences: queue.Queue[AudioChunk | str] = queue.Queue()
        self.stopped = threading.Event()


class Narrator:
    def __init__(
        self,
        synth: Synth,
        speaker: Speaker,
        voices: Mapping[Language, VoiceConfig],
        cache: ReadingCache,
        post: Callable[[Event], None],
    ) -> None:
        self._synth = synth
        self._speaker = speaker
        self._voices = voices
        self._cache = cache
        self._post = post
        self._lock = threading.Condition()
        # Requests waiting for the Synth worker; each new one replaces the last.
        self._wanted_voice: Language | None = None
        self._waiting: _Reading | None = None
        self._current: _Reading | None = None  # the Reading in progress, until it ends
        self._loaded: Language | None = None  # the Voice in memory; only the worker uses it

    def start(self) -> None:
        """Start the Synth worker. Call once, before anything else."""
        threading.Thread(target=self._work_forever, name="synth", daemon=True).start()

    def load(self, language: Language) -> None:
        """Load the Voice for ``language`` in the background, if it is not loaded."""
        with self._lock:
            self._wanted_voice = language
            self._lock.notify()

    def read(self, reading_id: int, entry: Entry, language: Language) -> None:
        """Stop any Reading in progress and read ``entry``'s Description in ``language``."""
        text = entry.description
        reading = _Reading(reading_id, text, language, key(text, self._voices[language]))
        with self._lock:
            self._stop_current()
            self._current = reading
            # The Reading's player asks the Synth worker for it, if it is not cached.
            # Its Voice is the one wanted now either way.
            self._wanted_voice = language
            self._lock.notify()
        threading.Thread(
            target=self._play, args=(reading,), name=f"reading-{reading_id}", daemon=True
        ).start()

    def stop(self) -> None:
        """Stop the Reading in progress at once, if there is one."""
        with self._lock:
            self._stop_current()

    def _stop_current(self) -> None:
        reading = self._current
        if reading is None:
            return
        self._current = None
        if self._waiting is reading:
            self._waiting = None
        reading.stopped.set()
        reading.sentences.put(_END)  # wakes its player if it waits for a sentence
        self._speaker.stop()

    # ---- the Synth worker ----

    def _work_forever(self) -> None:
        while True:
            with self._lock:
                self._lock.wait_for(
                    lambda: self._waiting is not None or self._wanted_voice is not None
                )
                reading, self._waiting = self._waiting, None
                language = reading.language if reading else self._wanted_voice
                self._wanted_voice = None
            assert language is not None
            try:
                self._have_voice(language)
                if reading is not None:
                    self._synthesise(reading)
            except Exception:
                log.exception("Voice %s: loading or synthesis failed", language)
                if reading is not None:
                    reading.sentences.put(_FAILED)

    def _have_voice(self, language: Language) -> None:
        if self._loaded == language:
            return
        voice = self._voices[language]
        self._post(VoiceLoading(language))
        self._loaded = None  # the old Voice goes as the new one loads
        self._synth.load(voice.model, voice.speaker)
        self._loaded = language
        self._post(VoiceReady(language))

    def _synthesise(self, reading: _Reading) -> None:
        if reading.stopped.is_set():
            return
        for sentence in self._synth.synthesize(reading.text):
            if reading.stopped.is_set():
                return  # the sentence just made is thrown away
            reading.sentences.put(sentence)
        reading.sentences.put(_END)

    # ---- a Reading's player ----

    def _play(self, reading: _Reading) -> None:
        """Play from the cache or sentence by sentence; always end with one ``ReadingFinished``."""
        stopped = True
        try:
            cached = self._cache.get(reading.cache_key)
            if cached is not None:
                if not reading.stopped.is_set():
                    self._speaker.play(cached)
                stopped = reading.stopped.is_set()
            else:
                self._ask_synth(reading)
                stopped = self._play_sentences(reading)
        except Exception:
            log.exception("Reading %d: playback failed", reading.id)
        finally:
            with self._lock:
                reading.stopped.set()  # if playback failed, the Synth worker stops too
                if self._current is reading:
                    self._current = None
            self._post(ReadingFinished(reading.id, stopped))

    def _ask_synth(self, reading: _Reading) -> None:
        with self._lock:
            if self._current is reading:  # not stopped or replaced already
                self._waiting = reading
                self._lock.notify()

    def _play_sentences(self, reading: _Reading) -> bool:
        """Play and cache sentences until the last one; return whether the Reading stopped."""
        writer = self._cache.writer(reading.cache_key)
        try:
            while True:
                sentence = reading.sentences.get()
                if reading.stopped.is_set() or sentence == _FAILED:
                    return True
                if sentence == _END:
                    writer.keep()
                    return False
                assert isinstance(sentence, AudioChunk)
                writer.add(sentence)
                self._speaker.play(sentence)
        finally:
            writer.discard()  # does nothing once kept
