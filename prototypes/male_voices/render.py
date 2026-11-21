"""PROTOTYPE - throwaway. Answers: which male Piper Voice for English and French?

Renders one invented, Pokedex-style sentence (not game text) with each licence-clean
male candidate, one voice per process run so RAM is measured cleanly, and prints
model load time, first-audio latency, RTF and peak RSS.

Run on the Pi (needs `pip install piper-tts` and voices in ./voices):
    for v in voices/*.onnx; do python render.py "$v"; done
Writes out/<voice>.wav and appends a line to out/results.tsv
"""

import resource
import sys
import time
import wave
from pathlib import Path

from piper import PiperVoice, SynthesisConfig

HERE = Path(__file__).parent
OUT = HERE / "out"

TEXT = {
    "en": "Sparklet, the Flash Pokémon. It lives in damp caves and stores electricity "
    "in its tail. When frightened, it gives off a blinding glow.",
    "fr": "Étincelin, le Pokémon Éclair. Il vit dans les grottes humides et accumule "
    "l'électricité dans sa queue. Quand il a peur, il émet une lueur aveuglante.",
}
SPEAKER = {"fr_FR-upmc-medium": "pierre"}  # multi-speaker models: pick the male speaker


def main(model_path):
    model = Path(model_path)
    name = model.stem
    t0 = time.monotonic()
    voice = PiperVoice.load(str(model))
    load_s = time.monotonic() - t0

    cfg = None
    if name in SPEAKER:
        cfg = SynthesisConfig(speaker_id=voice.config.speaker_id_map[SPEAKER[name]])

    sr = voice.config.sample_rate
    t0 = time.monotonic()
    first = None
    pcm = b""
    for chunk in voice.synthesize(TEXT[name[:2]], syn_config=cfg):
        first = first or time.monotonic() - t0
        pcm += chunk.audio_int16_bytes
    synth_s = time.monotonic() - t0
    audio_s = len(pcm) / 2 / sr

    OUT.mkdir(exist_ok=True)
    with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm)

    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    row = f"{name}\t{sr}\t{load_s:.1f}\t{first:.1f}\t{audio_s:.1f}\t{synth_s / audio_s:.2f}\t{rss_mb:.0f}"
    print(row)
    with open(OUT / "results.tsv", "a") as f:
        f.write(row + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
