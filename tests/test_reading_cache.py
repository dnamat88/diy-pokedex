"""The Reading cache's delicate rules: what makes a key, and which files eviction removes."""

import os
from pathlib import Path

import pytest

from pokedex.config import VoiceConfig
from pokedex.ports import AudioChunk
from pokedex.reading_cache import ReadingCache, key

VOICE = VoiceConfig(model="xx_XX-invented-medium", speaker="ada")
TEXT = "An invented Description. It has two sentences."
RATE = 16000


def chunk(size: int) -> AudioChunk:
    return AudioChunk(pcm=b"\x01\x00" * (size // 2), sample_rate=RATE)


def cache_one(cache: ReadingCache, k: str, size: int) -> None:
    writer = cache.writer(k)
    writer.add(chunk(size))
    writer.keep()


def test_the_key_changes_with_the_text_the_voice_model_and_the_speaker_id() -> None:
    keys = {
        key(TEXT, VOICE),
        key("Another invented Description.", VOICE),
        key(TEXT, VoiceConfig(model="xx_XX-other-medium", speaker="ada")),
        key(TEXT, VoiceConfig(model=VOICE.model, speaker="bea")),
        key(TEXT, VoiceConfig(model=VOICE.model, speaker=None)),
    }
    assert len(keys) == 5
    assert key(TEXT, VOICE) == key(TEXT, VoiceConfig(model=VOICE.model, speaker="ada"))


def test_a_kept_reading_comes_back_as_one_chunk_at_the_voice_rate(tmp_path: Path) -> None:
    cache = ReadingCache(tmp_path / "readings", cap_bytes=10_000)
    writer = cache.writer("k")
    writer.add(AudioChunk(pcm=b"ab", sample_rate=22050))
    writer.add(AudioChunk(pcm=b"cdef", sample_rate=22050))
    assert cache.get("k") is None  # nothing until the Reading completes
    writer.keep()
    assert cache.get("k") == AudioChunk(pcm=b"abcdef", sample_rate=22050)


def test_a_discarded_reading_leaves_nothing_behind(tmp_path: Path) -> None:
    directory = tmp_path / "readings"
    cache = ReadingCache(directory, cap_bytes=10_000)
    writer = cache.writer("k")
    writer.add(chunk(100))
    writer.discard()
    assert cache.get("k") is None
    assert list(directory.iterdir()) == []


def test_a_hit_marks_the_file_as_just_played(tmp_path: Path) -> None:
    directory = tmp_path / "readings"
    cache = ReadingCache(directory, cap_bytes=10_000)
    cache_one(cache, "k", 100)
    os.utime(directory / "k.wav", (1, 1))
    cache.get("k")
    assert (directory / "k.wav").stat().st_mtime > 1


def test_a_write_over_the_cap_evicts_the_least_recently_played_files(tmp_path: Path) -> None:
    directory = tmp_path / "readings"
    cache = ReadingCache(directory, cap_bytes=2_500)
    for age, k in enumerate(["old", "middle", "recent"]):
        cache_one(cache, k, 700)
        os.utime(directory / f"{k}.wav", (1000 + age, 1000 + age))
    cache.get("old")  # played again: now the most recent

    cache_one(cache, "new", 700)  # four files of ~744 bytes are over 2 500

    assert sorted(p.stem for p in directory.iterdir()) == ["new", "old", "recent"]


def test_a_write_under_the_cap_evicts_nothing(tmp_path: Path) -> None:
    directory = tmp_path / "readings"
    cache = ReadingCache(directory, cap_bytes=10_000)
    for k in ["a", "b", "c"]:
        cache_one(cache, k, 700)
    assert len(list(directory.iterdir())) == 3


def test_the_file_just_written_is_never_evicted(tmp_path: Path) -> None:
    directory = tmp_path / "readings"
    cache = ReadingCache(directory, cap_bytes=100)
    cache_one(cache, "big", 700)
    assert cache.get("big") is not None


@pytest.mark.parametrize("damage", [b"", b"not a wav file"])
def test_a_damaged_file_is_a_miss_and_is_removed(tmp_path: Path, damage: bytes) -> None:
    directory = tmp_path / "readings"
    directory.mkdir()
    (directory / "k.wav").write_bytes(damage)
    cache = ReadingCache(directory, cap_bytes=10_000)
    assert cache.get("k") is None
    assert not (directory / "k.wav").exists()


def test_deleting_the_cache_directory_is_safe(tmp_path: Path) -> None:
    directory = tmp_path / "readings"
    cache = ReadingCache(directory, cap_bytes=10_000)
    cache_one(cache, "k", 100)
    for path in directory.iterdir():
        path.unlink()
    directory.rmdir()

    assert cache.get("k") is None
    cache_one(cache, "k", 100)  # the directory comes back on the next write
    assert cache.get("k") is not None


def test_leftovers_of_an_unfinished_write_are_removed_at_start(tmp_path: Path) -> None:
    directory = tmp_path / "readings"
    directory.mkdir()
    (directory / "k.1.part").write_bytes(b"cut short by a power loss")
    ReadingCache(directory, cap_bytes=10_000)
    assert list(directory.iterdir()) == []
