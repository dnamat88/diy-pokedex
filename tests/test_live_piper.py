"""Opt-in: one sentence per Voice through real Piper. Never run in CI.

Run with ``.venv/bin/pytest -m live -k piper``. The Voices are read from
``POKEDEX_VOICES_DIR``, or else from the data directory in
``config.example.toml``; a Voice whose files are missing is skipped.
"""

import os
from pathlib import Path

import pytest

from pokedex import config as config_module
from pokedex.adapters.synth import VOICES_DIR, PiperSynth
from pokedex.language import Language
from pokedex.selftest import SENTENCES
from tests.conftest import ROOT

pytestmark = pytest.mark.live

CONFIG = config_module.load(ROOT / "config.example.toml")


def voices_dir() -> Path:
    override = os.environ.get("POKEDEX_VOICES_DIR")
    return Path(override) if override else CONFIG.paths.data_dir / VOICES_DIR


@pytest.mark.parametrize("language", list(Language), ids=str)
def test_piper_speaks_one_sentence(language: Language) -> None:
    voice = CONFIG.language.voices[language]
    model = voices_dir() / f"{voice.model}.onnx"
    if not model.exists() or not Path(f"{model}.json").exists():
        pytest.skip(f"{voice.model} not downloaded to {voices_dir()}")
    synth = PiperSynth(voices_dir())
    synth.load(voice.model, voice.speaker)
    chunks = list(synth.synthesize(SENTENCES[language]))
    assert len(chunks) == 2  # two sentences
    for chunk in chunks:
        assert chunk.sample_rate in {16000, 22050}
        assert len(chunk.pcm) > chunk.sample_rate // 2  # over 0.25 s of 16-bit audio
        assert len(chunk.pcm) % 2 == 0
