"""Synth adapter: Piper (``piper-tts``, GPL-3.0, installed separately) on the CPU.

Voices live in ``<data dir>/voices/`` as ``<model>.onnx`` plus ``<model>.onnx.json``;
setup downloads them. Only one Voice is ever in memory: the old one is
dropped before the new one loads.

A Voice is loaded as ``PiperVoice.load`` would, except that the onnxruntime
session is made without memory reuse. Planning that reuse for the ~3000 nodes
of a Voice took 10-20 s on a Pi 3B+, almost all of each load; without it a
Voice loads in about 4 s and speaks as fast (#66).
"""

import json
from collections.abc import Iterator
from pathlib import Path

from pokedex.ports import AudioChunk

VOICES_DIR = "voices"


class PiperSynth:
    def __init__(self, voices_dir: Path) -> None:
        self._voices_dir = voices_dir
        self._voice = None
        self._options = None

    def load(self, model: str, speaker: str | None) -> None:
        self._voice = self._options = None  # free the old Voice's memory first
        import onnxruntime
        from piper import PiperConfig, PiperVoice, SynthesisConfig

        path = self._voices_dir / f"{model}.onnx"
        config = PiperConfig.from_dict(json.loads(Path(f"{path}.json").read_text(encoding="utf-8")))
        options = onnxruntime.SessionOptions()
        options.enable_mem_reuse = False
        session = onnxruntime.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        voice = PiperVoice(session=session, config=config)
        speaker_id = voice.config.speaker_id_map[speaker] if speaker else None
        self._options = SynthesisConfig(speaker_id=speaker_id)
        self._voice = voice

    def synthesize(self, text: str) -> Iterator[AudioChunk]:
        if self._voice is None:
            raise RuntimeError("no Voice loaded")
        for chunk in self._voice.synthesize(text, syn_config=self._options):
            yield AudioChunk(pcm=chunk.audio_int16_bytes, sample_rate=chunk.sample_rate)
