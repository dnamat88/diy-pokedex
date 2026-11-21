"""PROTOTYPE - throwaway. Answers: does a robot effect make the Voice sound like a Pokedex?

Renders one invented, Pokedex-style sentence (not game text) per Language with the pure
Piper Voice and three robot variants, so the maintainer can listen and choose.

Each effect is a pure function `samples -> samples` applied to one audio chunk (Piper
yields one chunk per sentence), the shape the Narrator slot expects. No ffmpeg.

Run (needs `pip install piper-tts numpy` and the voices downloaded into ./voices):
    python render.py
Writes out/<lang>-<variant>.wav
"""

import wave
from pathlib import Path

import numpy as np
from piper import PiperVoice

HERE = Path(__file__).parent
OUT = HERE / "out"

TEXTS = {
    "it": (
        "it_IT-paola-medium",
        "Scintillo, il Pokémon Lampo. Vive nelle grotte umide e accumula elettricità "
        "nella coda. Quando si spaventa, emette un bagliore accecante.",
    ),
    "itm": (  # only male Italian Piper voice; x_low, 16 kHz; dataset licence unclear
        "it_IT-riccardo-x_low",
        "Scintillo, il Pokémon Lampo. Vive nelle grotte umide e accumula elettricità "
        "nella coda. Quando si spaventa, emette un bagliore accecante.",
    ),
    "en": (
        "en_US-joe-medium",
        "Sparklet, the Flash Pokémon. It lives in damp caves and stores electricity "
        "in its tail. When frightened, it gives off a blinding glow.",
    ),
}


# --- effects: pure, chunk-local (a chunk may grow by its echo tail) -------------------

def pure(x, sr):
    return x


def ring(x, sr, hz=40.0, mix=0.6):
    """Ring modulation: multiply by a low sine. Classic 'robot' timbre."""
    t = np.arange(len(x)) / sr
    return (1 - mix) * x + mix * x * np.sin(2 * np.pi * hz * t)


def comb(x, sr, delay_ms=12.0, feedback=0.55, tail_ms=120.0):
    """Short feedback delay: metallic, 'speaking through a device' resonance."""
    d = int(sr * delay_ms / 1000)
    y = np.concatenate([x, np.zeros(int(sr * tail_ms / 1000))])
    for i in range(d, len(y)):
        y[i] += feedback * y[i - d]
    return y / (1 + feedback)


def echo(x, sr, delay_ms=70.0, decay=0.3):
    d = int(sr * delay_ms / 1000)
    y = np.concatenate([x, np.zeros(d)])
    y[d:] += decay * x
    return y


def chorus(x, sr, base_ms=20.0, depth_ms=3.0, rate_hz=0.8, mix=0.5):
    n = np.arange(len(x))
    lag = (base_ms + depth_ms * np.sin(2 * np.pi * rate_hz * n / sr)) * sr / 1000
    idx = np.clip(n - lag, 0, len(x) - 1)
    return (1 - mix) * x + mix * np.interp(idx, n, x)


def bandpass(x, sr, lo=300.0, hi=3400.0):
    """Small-speaker / radio band via FFT mask (fine for a chunk-sized buffer)."""
    f = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / sr)
    f[(freqs < lo) | (freqs > hi)] = 0
    return np.fft.irfft(f, len(x))


VARIANTS = {
    "A-pure": pure,
    "B-ring40": lambda x, sr: ring(x, sr, hz=40.0, mix=0.6),
    "C-ring30-metal": lambda x, sr: comb(ring(x, sr, hz=30.0, mix=0.35), sr),
    "D-radio-chorus-echo": lambda x, sr: echo(chorus(bandpass(x, sr), sr), sr),
}


def normalise(x, peak=0.9):
    m = np.max(np.abs(x)) or 1.0
    return x * (peak / m)


def write_wav(path, x, sr):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def main():
    OUT.mkdir(exist_ok=True)
    for lang, (voice_name, text) in TEXTS.items():
        voice = PiperVoice.load(str(HERE / "voices" / f"{voice_name}.onnx"))
        chunks = [c.audio_float_array.astype(np.float64) for c in voice.synthesize(text)]
        sr = voice.config.sample_rate
        for name, fx in VARIANTS.items():
            out = np.concatenate([fx(c, sr) for c in chunks])  # per chunk, as in Narrator
            write_wav(OUT / f"{lang}-{name}.wav", normalise(out), sr)
            print(f"{lang}-{name}: {len(out) / sr:.1f} s, {len(chunks)} chunks")


if __name__ == "__main__":
    main()
