"""The Narrator's delicate rules, checked on the Narrator directly.

Its threads make these hard to see through the screen: exactly one
ReadingFinished per Reading, the last Voice asked for wins, and the next
sentence is synthesised while the current one plays.
"""

import threading
from collections.abc import Iterator

import pytest

from pokedex.config import Config
from pokedex.device import Event, ReadingFinished, VoiceLoading, VoiceReady
from pokedex.dex import Dex, Entry
from pokedex.language import Language
from pokedex.narrator import Narrator
from tests.dex_fixtures import MOSSLING
from tests.fakes import WAIT_S, FakeSpeaker, FakeSynth, sentences, wait_until


class Posted:
    """The events the Narrator posted, in order."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self._lock = threading.Lock()

    def __call__(self, event: Event) -> None:
        with self._lock:
            self.events.append(event)

    def finished(self) -> list[ReadingFinished]:
        with self._lock:
            return [e for e in self.events if isinstance(e, ReadingFinished)]

    def wait_finished(self, count: int) -> list[ReadingFinished]:
        wait_until(lambda: len(self.finished()) >= count, f"{count} ReadingFinished")
        return self.finished()


@pytest.fixture
def synth() -> FakeSynth:
    return FakeSynth()


@pytest.fixture
def speaker() -> FakeSpeaker:
    return FakeSpeaker()


@pytest.fixture
def posted() -> Posted:
    return Posted()


@pytest.fixture
def narrator(
    config: Config, synth: FakeSynth, speaker: FakeSpeaker, posted: Posted
) -> Iterator[Narrator]:
    narrator = Narrator(synth, speaker, config.language.voices, posted)
    narrator.start()
    yield narrator
    speaker.let_play()
    synth.loading.open()


@pytest.fixture
def entry(dex: Dex) -> Entry:
    return dex.entry(MOSSLING, None, Language.EN)


def test_the_next_sentence_is_made_while_the_current_one_plays(
    narrator: Narrator, synth: FakeSynth, speaker: FakeSpeaker, posted: Posted, entry: Entry
) -> None:
    synth.loading.open()
    speaker.playing.close()
    narrator.read(1, entry, Language.EN)

    assert speaker.playing.reached.wait(WAIT_S)
    first, second = sentences(entry.description)
    wait_until(lambda: synth.made == [first, second], "the second sentence made")
    assert speaker.played == [first]

    speaker.let_play()
    assert posted.wait_finished(1) == [ReadingFinished(1, stopped=False)]
    assert speaker.played == [first, second]
    assert posted.events == [
        VoiceLoading(Language.EN),
        VoiceReady(Language.EN),
        ReadingFinished(1, stopped=False),
    ]


def test_stop_cuts_the_sentence_short_and_plays_no_more(
    narrator: Narrator, synth: FakeSynth, speaker: FakeSpeaker, posted: Posted, entry: Entry
) -> None:
    synth.loading.open()
    speaker.playing.close()
    narrator.read(1, entry, Language.EN)
    assert speaker.playing.reached.wait(WAIT_S)

    narrator.stop()
    assert posted.wait_finished(1) == [ReadingFinished(1, stopped=True)]
    assert speaker.stops == 1

    # Exactly one ReadingFinished: the next Reading's is the only other one.
    speaker.let_play()
    narrator.read(2, entry, Language.EN)
    assert posted.wait_finished(2) == [
        ReadingFinished(1, stopped=True),
        ReadingFinished(2, stopped=False),
    ]
    first, second = sentences(entry.description)
    assert speaker.played == [first, first, second]


def test_a_new_reading_stops_the_one_in_progress(
    narrator: Narrator, synth: FakeSynth, speaker: FakeSpeaker, posted: Posted, entry: Entry
) -> None:
    synth.loading.open()
    speaker.playing.close()
    narrator.read(1, entry, Language.EN)
    assert speaker.playing.reached.wait(WAIT_S)

    narrator.read(2, entry, Language.EN)
    speaker.let_play()
    finished = posted.wait_finished(2)
    assert sorted(finished, key=lambda f: f.reading_id) == [
        ReadingFinished(1, stopped=True),
        ReadingFinished(2, stopped=False),
    ]


def test_a_reading_stopped_while_its_voice_loads_ends_at_once_and_says_nothing(
    narrator: Narrator, synth: FakeSynth, speaker: FakeSpeaker, posted: Posted, entry: Entry
) -> None:
    narrator.read(1, entry, Language.EN)
    assert synth.loading.reached.wait(WAIT_S)

    narrator.stop()
    assert posted.wait_finished(1) == [ReadingFinished(1, stopped=True)]

    # The load already started is not interrupted, but nothing is synthesised or played.
    synth.loading.open()
    wait_until(lambda: VoiceReady(Language.EN) in posted.events, "the Voice ready")
    assert synth.made == []
    assert speaker.played == []


def test_with_several_loads_asked_for_the_last_one_wins(
    narrator: Narrator, synth: FakeSynth, posted: Posted
) -> None:
    narrator.load(Language.EN)
    assert synth.loading.reached.wait(WAIT_S)  # loading English now

    narrator.load(Language.FR)
    narrator.load(Language.IT)
    synth.loading.open()
    wait_until(lambda: VoiceReady(Language.IT) in posted.events, "the Italian Voice ready")

    # French was never loaded: one Voice at a time (FakeSynth checks), the last one asked for.
    assert synth.loads == [("en_US-joe-medium", None), ("it_IT-riccardo-x_low", None)]
    assert posted.events == [
        VoiceLoading(Language.EN),
        VoiceReady(Language.EN),
        VoiceLoading(Language.IT),
        VoiceReady(Language.IT),
    ]


def test_a_loaded_voice_is_not_loaded_again(
    narrator: Narrator, synth: FakeSynth, posted: Posted, entry: Entry
) -> None:
    synth.loading.open()
    narrator.load(Language.EN)
    narrator.read(1, entry, Language.EN)
    posted.wait_finished(1)
    narrator.read(2, entry, Language.EN)
    posted.wait_finished(2)
    assert synth.loads == [("en_US-joe-medium", None)]


def test_an_error_while_synthesising_ends_the_reading_as_stopped(
    narrator: Narrator,
    synth: FakeSynth,
    speaker: FakeSpeaker,
    posted: Posted,
    entry: Entry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    synth.loading.open()
    synth.broken = RuntimeError("an invented Synth bug")
    narrator.read(1, entry, Language.EN)
    assert posted.wait_finished(1) == [ReadingFinished(1, stopped=True)]
    assert speaker.played == sentences(entry.description)[:1]
    assert "an invented Synth bug" in caplog.text

    # The Synth worker is still there for the next Reading.
    synth.broken = None
    narrator.read(2, entry, Language.EN)
    assert posted.wait_finished(2)[-1] == ReadingFinished(2, stopped=False)
