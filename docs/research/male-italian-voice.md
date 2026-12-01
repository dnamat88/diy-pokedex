# Is there a high-quality male Italian voice for on-device TTS?

> **Historical snapshot** from 2026-11-21, research for [#19](https://github.com/dnamat88/diy-pokedex/issues/19). Decision: the Italian Voice is `it_IT-riccardo-x_low` (see #19 and [CREDITS.md](../../CREDITS.md)). Kept for the one route it describes to a better male Italian Voice: fine-tuning our own Piper medium voice from the `serena` checkpoint.

Research for [#19](https://github.com/dnamat88/diy-pokedex/issues/19). Facts only, no decision.
Constraints: Pi 3B+ (aarch64, ~900 MB RAM, one Voice in RAM, budget about 250–325 MB), Piper medium measured at RTF ≈ 1.0 ([#10](https://github.com/dnamat88/diy-pokedex/issues/10), [#17](https://github.com/dnamat88/diy-pokedex/issues/17)). The repo is MIT and public, so every voice must be one a cloner may legally download and use.

## Short answer

**No ready-made, licence-clean, medium-or-better male Italian voice exists today** for Piper or any other engine that fits a Pi 3B+.

- The only clean male voice is the official `it_IT-riccardo-x_low` (16 kHz, lowest tier). Its dataset licence (M-AILABS) **is actually clean**: BSD-style and allows commercial use. It works as a fallback, but it is lower quality than the female medium voices.
- The only community male medium Piper voice (OpenVoiceOS / Phoonnx `miro`) is **CC BY-NC-ND 4.0**, so it is out.
- Kokoro-82M has a male Italian voice (`im_nicola`, Apache-2.0), but it is graded C by its author and runs at **RTF ≈ 3.2 on a Pi 4** with 4 threads. It is too slow for live speech on a 3B+.
- The realistic path to a *good* male voice is to **fine-tune our own Piper medium voice**. Start from the CC BY 4.0 `serena` medium checkpoint and train on a male Italian dataset under a clean licence. A synthetic dataset made with Apache-2.0 Qwen3-TTS (the same recipe that produced `serena`) or a LibriVox-derived single speaker (M-AILABS or MLS) would work. A GPU run of roughly 10 hours is enough.

## Candidates compared

| Candidate | Engine | Quality / sample rate | Model licence | Dataset licence | Pi 3B+ feasibility |
|---|---|---|---|---|---|
| `it_IT-riccardo-x_low` (official) | Piper | x_low, 16 kHz, 28 MB onnx | none stated (card says "See URL") | M-AILABS: BSD-style, commercial OK, keep notice | **Yes**, faster than medium |
| `pipertts_it-IT_miro` (OpenVoiceOS / Phoonnx) | Piper | medium-class VITS, 22.05 kHz | **CC BY-NC-ND 4.0** | CC BY-NC-ND 4.0 (synthetic) | Would run like medium, but **licence blocks it** |
| Kokoro-82M `im_nicola` | Kokoro (via `kokoro` or sherpa-onnx) | grade C, 24 kHz, 310 MB onnx + 26 MB voices | Apache-2.0 | "permissive/non-copyrighted" (author's statement) | **No for live** (RTF 3.2 on Pi 4 at 4 threads; RAM over budget). Possibly OK for pre-rendering |
| Own fine-tune from `serena` medium checkpoint | Piper | medium, 22.05 kHz, ~63 MB | ours (must respect CC BY 4.0 of base) | depends on dataset (see below) | **Yes**, same as paola/serena medium (RTF ≈ 1.0) |
| Meta MMS-TTS `ita` | VITS (transformers) | — | **CC BY-NC 4.0** | — | Licence blocks it |
| Coqui XTTS-v2 | XTTS | 24 kHz, large | **Coqui Public Model License** (non-commercial) | — | No: too big for the Pi, and licence |

## Piper ecosystem beyond the official list

- The official catalogue `voices.json` lists exactly four Italian voices: `paola-medium` (63 MB), `riccardo-x_low` (28 MB), `serena-medium` (64 MB) and `serena-high` (114 MB). Only riccardo is male. [voices.json](https://huggingface.co/rhasspy/piper-voices/blob/main/voices.json)
- `riccardo` MODEL_CARD: x_low, 16,000 Hz, dataset M-AILABS, "License: See URL", trained from scratch. [MODEL_CARD](https://huggingface.co/rhasspy/piper-voices/blob/main/it/it_IT/riccardo/x_low/MODEL_CARD)
- OpenVoiceOS / TigreGotico published new Piper voices, with male and female voices for it-IT among them. [piper1-gpl discussion #27](https://github.com/OHF-Voice/piper1-gpl/discussions/27). The Italian male is `miro`:
  - Model card: "License: cc-by-nc-nd-4.0", 22,050 Hz, male, 1 speaker, fine-tuned from `Phoonnx/pipertts_pt-PT_miro`, trained on `Phoonnx/tts-train-synthetic-miro_it-IT`. [model card](https://huggingface.co/OpenVoiceOS/pipertts_it-IT_miro)
  - Dataset: 1,150 clips "synthesized with text-to-speech and adapted to the Miro speaker identity". CC BY-NC-ND 4.0, and commercial use or derivatives need a separate licence from TigreGotico. [dataset card](https://huggingface.co/datasets/Phoonnx/tts-train-synthetic-miro_it-IT)
  - Verdict: non-commercial and no-derivatives, so it is not suitable for a public MIT project that cloners may use freely.
- The sherpa-onnx port `csukuangfj/vits-piper-it_IT-dii-high` is female and CC BY-NC-SA 4.0. [model page](https://huggingface.co/csukuangfj/vits-piper-it_IT-dii-high)
- No other community male Italian Piper voice with a stated licence turned up on Hugging Face or in the Piper voice docs. [piper1-gpl VOICES.md](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/VOICES.md)

## Is riccardo's M-AILABS licence clean? Yes

From the dataset's own repository: [m-ailabs-dataset README](https://github.com/imdatceleste/m-ailabs-dataset)

- "Redistribution and use in any form, including any commercial use, with or without modification are permitted provided that…" redistributions of *source data* retain the copyright notice, and the holders' names are not used to endorse derived products. Then a standard as-is disclaimer. This is effectively a BSD-2/3-style licence.
- "Any license restrictions you may find in downloaded data is removed herewith, only valid license (which is even more free than before) is shown above."
- Source audio: "recorded by the LibriVox project and is also in the public domain – *except for Ukrainian*". Texts date from 1884–1964 and are in the public domain. The Italian set is 127 h 40 m, female and male.
- Consequences: commercial use is fine, there is no NC or SA, and no attribution is needed for a trained model. If we ever redistribute the data itself, we must keep the notice. For hygiene, ship riccardo's MODEL_CARD plus the M-AILABS notice if we bundle the voice.
- Caveat: the riccardo card does not name which M-AILABS speaker or book was used. The licence covers the whole dataset (except Ukrainian), so this does not change the answer.

## Fine-tuning our own Piper voice

Training guidance from [piper1-gpl TRAINING.md](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/TRAINING.md):

- Audio needed: a fine-tune from a checkpoint works with under ~5 h, or ~10–15 h. Training from scratch needs 15–30 h. Fine-tuning from a checkpoint "will speed up training a lot", even from another language. "Only `medium` quality checkpoints are supported without tweaking other settings."
- Epochs: "2,000 epochs is the recipe behind recent voices made from 0.9–4 h of audio". For 10–15 h, 650–850 epochs.
- Cost: on an H100 (batch 48) an epoch takes "roughly 9 s plus 4 s per hour of audio". So a 2 h voice at 2,000 epochs is about 10 h. An RTX 3090 needs about 25 s per hour of audio per epoch. 8 GB VRAM has been reported to work.

The best Italian base is the `serena` medium checkpoint: [committa/it_IT-serena-checkpoint](https://huggingface.co/committa/it_IT-serena-checkpoint), CC BY 4.0, 22.05 kHz. Its card says it can be resumed for "female and male target voices". The timbre comes from the new data, and Italian phonemes and prosody are already learned, so convergence is fast.

Candidate male datasets:

| Dataset | Licence | Notes |
|---|---|---|
| M-AILABS `it_IT` (male speakers) | BSD-style, commercial OK ([README](https://github.com/imdatceleste/m-ailabs-dataset)) | Single-speaker LibriVox audiobooks. Same source as riccardo, so the voice would be the same, but at medium quality. Audiobook style and old texts. Download hosted on the author's site. |
| Multilingual LibriSpeech (MLS) Italian | CC BY 4.0 ([OpenSLR 94](https://www.openslr.org/94/)) | LibriVox-derived and multi-speaker. A single male reader with several hours would have to be picked out by speaker ID. 16 kHz in MLS, which caps quality below 22.05 kHz. |
| Synthetic, made with Qwen3-TTS | Qwen3-TTS weights Apache-2.0 ([model card](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice)) | This is how `serena` was made. 27 h generated with Qwen3-TTS-1.7B-Base by cloning a *synthetic* preset voice, with Tatoeba transcripts (CC BY 2.0 FR) ([dataset card](https://huggingface.co/datasets/committa/serena-synthetic-it-27h)). Qwen3-TTS supports Italian. Its preset males (Ryan, Aiden, Uncle_Fu, Dylan, Eric) are native English or Chinese speakers, so an Italian accent is not guaranteed. A synthetic reference voice avoids cloning a real person. |
| Common Voice Italian | audio CC0 (historically). Now distributed via Mozilla Data Collective ([cv-dataset](https://github.com/common-voice/cv-dataset)) | Crowd-sourced, many speakers, few minutes each, variable microphones. A poor fit for single-speaker TTS. The current download terms were not checked. |

## Other offline engines

- **Kokoro-82M**: weights Apache-2.0, 82 M parameters, 24 kHz. Trained on "permissive/non-copyrighted audio data" ([model card](https://huggingface.co/hexgrad/Kokoro-82M)). The Italian voices are `if_sara` (F) and `im_nicola` (M), both target quality B, training data "MM minutes" (tens of minutes), and overall grade **C**. The author warns non-English support "may be absent or thin due to weak G2P and/or lack of training data" ([VOICES.md](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md)). Speed from sherpa-onnx on a **Pi 4**, `kokoro-multi-lang-v1_0`: RTF 7.6 / 4.5 / 3.4 / 3.2 at 1–4 threads, with model.onnx at 310 MB ([sherpa-onnx Kokoro docs](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/kokoro.html)). A 3B+ will be slower still, and the model alone uses up the one-Voice RAM budget. Rough estimate (not measured): pre-rendering ~1,000 species × ~15 s at RTF ≥ 4 is ≥ 16 h of compute.
- **Meta MMS-TTS** (VITS per language, `mms-tts-ita`): CC BY-NC 4.0 ([facebook/mms-tts](https://huggingface.co/facebook/mms-tts)). Out.
- **Coqui XTTS-v2**: Italian supported, Coqui Public Model License ([model card](https://huggingface.co/coqui/XTTS-v2)). Non-commercial and far too heavy for a 3B+. Out.
- **Qwen3-TTS** (0.6B/1.7B): Apache-2.0, Italian supported. Far too heavy for a Pi 3B+ at run time. Useful only on a workstation, to generate a training set.
- espeak-ng formant voices fit easily but are the robotic sound the maintainer already rejected in [#18](https://github.com/dnamat88/diy-pokedex/issues/18). Not surveyed further.

## Open / uncertain

- No one has listened to the candidates side by side. Riccardo x_low vs paola/serena medium vs Kokoro `im_nicola` is a listening test for the maintainer.
- Fine-tune quality is unproven until someone trains it. The size of the base checkpoint's female bias on a male target is not documented, beyond the card's claim that it works.
- Qwen3-TTS output terms beyond the Apache-2.0 weight licence (any separate usage policy) were not verified. Italian accent quality of its male presets is unknown.
- Kokoro RTF and RSS on a 3B+ itself, and int8 variants, were not measured.
