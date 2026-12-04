# Can image embeddings pick the right Form before the vision model answers?

> **Historical snapshot** from 2026-12-02, research for [#107](https://github.com/dnamat88/diy-pokedex/issues/107). The design it fed is proposed in [#110](https://github.com/dnamat88/diy-pokedex/issues/110), not decided yet. Outdated: several images per request is no longer untested. It works live with up to 9 images, and the measurements on real photos are in #110. Kept for the API facts, prices and on-device options.

Research for issue #107. Facts and sources only, no decision. Sources were checked on 2026-12-02.

The idea: embed the photo, find the 4–5 Dex artworks whose embeddings are closest, and send the photo plus those artworks to the vision model with the question "which reference shows the same Pokémon?". Artwork embeddings are computed once at Prefetch time. Only the photo is embedded per Scan. In the examples below, "Mossling" is an invented Species and "a regional Form" stands for any Alola, Galar, Hisui or Paldea Form.

## TL;DR

- **Workers AI has one image-embedding model: `@cf/google/embeddinggemma-2`.** It takes text, images, video and audio and returns a 768-number vector (128, 256 or 512 on request). Images go in as base64 data URIs, about 260 tokens each. The price is 154 Neurons per million input tokens, so about **0.04 Neurons per image**. Embedding all ~1,300 artworks once is about 52 Neurons. The model is Apache 2.0, and Cloudflare marks it "Zero data retention". [1][2][3]
- **Other APIs fail the "recurring free quota" rule.** Voyage's free multimodal allowance is a grant "for every account", and Jina's is a one-time trial. Cohere and Google were already excluded. [9][10]
- **On-device:** the small, permissively licensed image encoders have ONNX (Open Neural Network Exchange) files from 12 MB to 95 MB (int8). Candidates are DINOv2-small (Apache 2.0), TinyCLIP-8M (MIT), SigLIP2-base and Nomic Embed Vision v1.5 (Apache 2.0, about 90M parameters). **MobileCLIP and MobileCLIP2 fail on licence:** Apple's weights are "exclusively for Research Purposes", and that excludes "use in any commercial product". **No primary Cortex-A53 benchmark exists for any of them.** Speed must be measured. [11][12][13][14][15][16][17]
- **Several images per request:** the published input schema for `@cf/google/gemma-4-26b-a4b-it` allows a `content` array of parts with `type: "image_url"`. It sets no maximum number of items. Cloudflare's docs give no image count limit, no size limit and no per-image token count. Gemma 4's model card says "Freely mix text and images in any order within a single prompt" and recommends putting images before the text. **This must be tested live.** [4][5][6][7]

## 1. Image-embedding APIs

### Workers AI

The Workers AI catalog lists one model under "Multimodal Embeddings". The only other image model is `@cf/microsoft/resnet-50`, which is documented as a classifier, not as an embedding model. [1]

| | `@cf/google/embeddinggemma-2` |
|---|---|
| Input | `messages[]`: each conversation gives one embedding. Content parts are `text`, `image_url`, `video_url`, `input_audio`. "Media must be sent as base64 data URIs. Remote URLs are not supported." [2] |
| Batch | One request can carry an array of conversations and returns one embedding each. No batch cap is stated. All content in *one* embedding shares an 8,192-token window. [2] |
| Image cost in tokens | "An image uses about 260 tokens." [2] (Google's model card says 280 tokens by default, with a 70–1,120 budget.) [3] |
| Output | 768 floats by default. `dimensions` can be 128, 256, 512 or 768 (Matryoshka truncation, which means keeping only the first numbers of the vector). "Queries and documents must use the same size." The card says re-normalise after truncation. [2][3] |
| Price | $0.0017 per million input tokens = **154 Neurons per million input tokens**. [4] |
| Data | "Zero data retention: Yes". [2] |
| Rate limit | Embeddings: 3,000 requests per minute. [5] |
| Model licence | Apache 2.0. The card also says deployments must follow the Gemma Prohibited Use Policy. [3] |
| Size | 740M parameters in total. Text and image alone are 440M (270M text model + 170M vision encoder). [3] |

**Arithmetic (not measured):**

- One photo per Scan: 260 tokens × 154 / 1,000,000 ≈ **0.04 Neurons**.
- All Dex artworks once: 1,300 × 260 ≈ 338,000 tokens ≈ **52 Neurons**, well inside the 10,000 Neurons per day of the Free plan. [4]

**Published quality numbers** (from the card, 768 dimensions): MIEB lite 65.67, MMEB v2 Image Hit@1 57.28. MIEB lite drops to 64.16 at 256 dimensions and 59.97 at 128. The card does not say how much of this is image-to-image retrieval. It says nothing about cartoons, illustrations or fine-grained recognition. [3]

**Image only, no text.** The Cloudflare docs say: "Do not add prefixes to images, video, or audio." Text inputs use task prefixes such as `task: search result | query: …`. [2]

### Other providers

| Provider | Image embedding | Free quota | Verdict against issue #11 |
|---|---|---|---|
| Voyage (`voyage-multimodal-3`, `-3.5`) | Yes | "The first 200M text tokens and 150B pixels … are free for every account." The page does not say it renews. [9] | Fails "recurring free quota" (reads as a one-off grant). Terms not checked further. |
| Jina (`jina-clip-v2`, `jina-embeddings-v4`, v5-omni) | Yes | One-time trial: "Once the free tokens are consumed, you can purchase additional tokens." [10] | Fails "recurring". Also, `jina-embeddings-v4` is under the Qwen Research License ("research and non-commercial use only"). [10] |
| Cohere | Yes | n/a | Already excluded: not for personal use. |
| Google (Vertex / Gemini embeddings) | Yes | n/a | Already excluded: under-18 ban. |

Nomic's hosted API and other providers were not checked. The same Nomic model can run on-device (see below).

## 2. On-device image encoders for the Pi

### Assumptions

- About **300–400 MB of RAM headroom** next to the running app on the Pi's 1 GB. This is an assumption, not a measurement.
- Only the **image** half of a CLIP-style model is needed. Photo and artworks are both images, so the text encoder is never loaded.
- onnxruntime runs on aarch64 (already used for Piper).

### Candidates

Sizes are from the Hugging Face file listings. "int8" is the `*_quantized.onnx` / `*_int8.onnx` file, a smaller copy that stores weights as 8-bit integers instead of 32-bit floats. Parameter counts are from model cards or names. Where a card gives none, "≈" means file size ÷ 4 bytes.

| Model | Image params | ONNX (image part) fp32 / int8 | Licence | Passes? |
|---|---|---|---|---|
| MobileNetV3-Large (timm, ImageNet classifier as feature extractor) | 5.5M, 0.2 GMACs at 224 px [18] | export needed (22 MB weights) | Apache 2.0 [18] | Yes |
| EfficientNet-B0 (timm) | 5.3M, 0.4 GMACs at 224 px [18] | export needed | Apache 2.0 [18] | Yes |
| TinyCLIP ViT-8M/16 (Microsoft) | 8M (name) | 94 / 24 MB, whole model incl. 3M text [14] | MIT [14] | Yes |
| MobileCLIP-S0 / MobileCLIP2-S0 (Apple) | 11.4M; 1.5 ms on iPhone 12 Pro [11] | 45.5 / 11.8 MB (S0 vision) [13] | Apple ML Research Model licence, research only [12] | **No** |
| MobileCLIP2-S2 | 35.7M; 3.6 ms on iPhone [11] | 143 MB fp32 [13] | same, research only [12] | **No** |
| DINOv2-small (Meta) | 22.1M; 46.8 GMACs at 518 px [18] | 88.5 / 24.4 MB [15] | Apache 2.0 [15] | Yes |
| DINOv3 ViT-S/16 (Meta) | 21.6M; 6.3 GMACs at 256 px [18] | 86.3 / 21.8 MB [15] | DINOv3 License: worldwide, needs "Built with DINOv3" attribution and a copy of the licence; HF original is gated (manual approval) [16] | Likely yes (read the full text before use) |
| TinyCLIP ViT-39M/16 | 39M (name) | 333 / 85 MB, whole model [14] | MIT (original repo) [14] | Yes |
| Jina CLIP v1 | ≈ 86M | 344 / 88 MB (vision) [14] | Apache 2.0 [14] | Yes |
| SigLIP2 base patch16-224 (Google) | ≈ 93M | 372 / 95 MB (vision) [14] | Apache 2.0 [14] | Yes |
| Nomic Embed Vision v1.5 | ≈ 93M | 375 / 97 MB [14] | Apache 2.0 [14] | Yes |
| Jina CLIP v2 | 865M (whole) [10] | 874 MB int8 (whole) [14] | CC BY-NC 4.0 [14] | **No** (non-commercial; too big) |
| EmbeddingGemma 2 (image path) | 170M vision + 270M text = 440M [3] | vision encoder 671 MB fp32 / 195 MB int8 / 109 MB q4, plus the text model [14] | Apache 2.0 [3] | Licence yes; **too big** for the Pi |

On the MobileCLIP licence: the weights file states the grant is "exclusively for Research Purposes", defined as "non-commercial scientific research and academic development activities". It adds: "'Research Purposes' does not include any commercial exploitation, product development or use in any commercial product or service." The code is MIT, but the weights are not. Re-exports on Hugging Face (`timm/MobileCLIP2-*`, ONNX copies) carry the same `apple-amlr` tag. [12][13]

On DINOv3: the licence text is not Apache. It names Meta Platforms Ireland as the contracting party for users in the EEA (European Economic Area). It sets no EU-specific exclusion like the Llama vision one. It bans uses linked to ITAR (US arms export rules), weapons and similar. Disputes go to California law and courts. [16]

### RAM fit (estimate, not measured)

An int8 ONNX file of 12–25 MB (TinyCLIP-8M, DINOv2-small, DINOv3-S, MobileNetV3) should load in well under 100 MB of resident memory, including onnxruntime itself. A ~95 MB int8 ViT-B-class encoder (SigLIP2-base, Nomic, Jina v1) is likely still inside a 300–400 MB headroom. fp32 copies of those (~370 MB) are not. EmbeddingGemma 2 on-device needs both the vision encoder and the 270M text model, so it does not fit. **Peak RSS (resident set size, the RAM a process really holds) must be measured on the Pi.**

### Encode time on a Cortex-A53

**No primary benchmark on a Cortex-A53 or a Pi 3 was found for any candidate.** The only first-party latency figures are Apple's, on an iPhone 12 Pro, for models that fail the licence. [11]

Rough order of magnitude, from compute size only:

- MobileNetV3 / EfficientNet-B0 (0.2–0.4 GMACs) are about 15–30× less work than a ViT-S at 224–256 px (about 5–6 GMACs). [18]
- A ViT-B at 224 px is roughly 3× a ViT-S.
- DINOv2's model card figure is at 518 px (46.8 GMACs). Its cost falls sharply at 224 px, because a ViT's work grows with the number of image patches. [18]

So expect the CNNs to be the fastest, ViT-S class models in the middle and ViT-B class models the slowest. Seconds for the latter would not be surprising on four A53 cores. That is a guess. **It must be measured** (single photo, int8 and fp32, 1 and 4 threads).

### Photo vs artwork: published evidence

- The CLIP paper reports that zero-shot CLIP is "much more robust to distribution shift than standard ImageNet models". Its test sets include ImageNet-R (renditions: art, cartoons and similar) and ImageNet Sketch. The same paper says CLIP is "poor on several types of fine-grained classification". [19]
- No primary source was found that measures retrieval from a **photo of a toy, card or print** to **official character artwork**, or that compares Forms of the same character. The EmbeddingGemma 2 card names no limitation on illustrations. [3] **This is the main unknown.** Two Forms of one Species can share outline and pose and differ mainly in colour and small features. A generic embedding may rank both close together. That would still help: the right answer only needs to be inside the top 4–5 candidates.

## 3. Several images in one Workers AI request

- **Schema.** On the `@cf/google/gemma-4-26b-a4b-it` page, the published input schema has `messages[].content` as either a string or an array (`minItems: 1`, **no `maxItems`**) of parts. The part `type` is one of `text`, `image_url`, `video_url`, `input_audio`, `file`. An `image_url` part has `url` (string) and `detail` (`auto` default, `low`, `high`). [6]
- **Limits.** The model page lists "Vision: Yes" and a 256,000-token context. Its examples are text-only. Neither the model page nor the platform limits page gives a maximum image count, image byte size, resolution or request-body limit. [5][6]
- **Price per image.** Gemma 4 costs 9,091 Neurons per million input tokens and 27,273 per million output tokens. The pricing page does not say how many tokens an image counts as for vision LLMs. [4] If an image counts as Gemma 4's default 280 tokens [7], then a photo plus 5 references is about 1,700 input tokens, about **15 Neurons per Scan**. That is an estimate, not a measurement.
- **OpenAI-compatible endpoint.** "Workers AI also supports OpenAI compatible API endpoints for `/v1/chat/completions` and `/v1/embeddings`." [6][8] The docs do not say whether multi-image content behaves the same there as on `/ai/run`.
- **Gemma 4 model card.** The card lists "Image with variable aspect ratio and resolution support (all models)" and says "Freely mix text and images in any order within a single prompt". It gives no maximum number of images. Visual token budgets are 70, 140, 280, 560 and 1,120 per image. Low budgets suit classification. Higher budgets keep fine detail. For best results, put "Image content before the text in your prompt". The 26B A4B model has a vision encoder of about 550M parameters and a 256K context. Licence: Apache 2.0. [7]

**Docs are silent on the multi-image limits, so a live test is needed.**

## What must be measured next

1. **Live multi-image call** to `@cf/google/gemma-4-26b-a4b-it` through `/v1/chat/completions`: 1 photo + 5 references (code-generated test images), check acceptance, the reported `usage` input tokens per image, latency, and behaviour at 6, 10 and 20 images.
2. **Live `embeddinggemma-2` call:** confirm the image path works with the project's credentials, the real token count per image, and latency from the Pi.
3. **Retrieval recall on real Scans:** for photos of toys, cards and prints of regional Forms, is the right Entry in the top 5 by cosine similarity? Compare EmbeddingGemma 2 (API) against one or two on-device encoders (DINOv2-small, TinyCLIP-8M or SigLIP2-base int8). This is the main open question.
4. **On the Pi:** encode time and peak RSS for the chosen on-device encoder(s), int8 vs fp32, 1 vs 4 threads, with the app running.
5. **End-to-end Neuron cost** per Scan with retrieval on, against the 10,000 Neurons/day Free plan.

## Sources

1. Workers AI models catalog: https://developers.cloudflare.com/workers-ai/models/
2. Workers AI, `embeddinggemma-2` model page (usage, schema, notes): https://developers.cloudflare.com/workers-ai/models/embeddinggemma-2/
3. EmbeddingGemma 2 model card, Google: https://gemma.ai/models/embeddinggemma/model-card-v2/ (redirected from https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2); Hugging Face `google/embeddinggemma-2` (created 2026-09-14, `license: apache-2.0`)
4. Workers AI pricing: https://developers.cloudflare.com/workers-ai/platform/pricing/
5. Workers AI limits: https://developers.cloudflare.com/workers-ai/platform/limits/
6. Workers AI, `gemma-4-26b-a4b-it` model page and its published input schema: https://developers.cloudflare.com/workers-ai/models/gemma-4-26b-a4b-it/
7. Gemma 4 model card, Google: https://gemma.ai/models/gemma-4/model-card/ (redirected from https://ai.google.dev/gemma/docs/core/model_card_4)
8. Workers AI OpenAI compatibility: https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/
9. Voyage AI pricing: https://docs.voyageai.com/docs/pricing
10. Jina AI embeddings page (free key, models, image tokens, licences): https://jina.ai/embeddings/
11. apple/ml-mobileclip README (parameter and iPhone 12 Pro latency table): https://github.com/apple/ml-mobileclip
12. apple/ml-mobileclip `LICENSE` (MIT, code) and `LICENSE_MODELS` (Apple Machine Learning Research Model licence, weights): https://github.com/apple/ml-mobileclip/blob/main/LICENSE_MODELS
13. Hugging Face: `apple/MobileCLIP-S0`, `apple/MobileCLIP2-S0`, `timm/MobileCLIP2-S0-OpenCLIP` (all `apple-amlr`); ONNX re-exports `Xenova/mobileclip_s0`, `plhery/mobileclip2-onnx`
14. Hugging Face model pages and file listings: `wkcn/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M`, `wkcn/TinyCLIP-ViT-39M-16-Text-19M-YFCC15M`, `onnx-community/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M-ONNX`, `onnx-community/TinyCLIP-ViT-39M-16-Text-19M-YFCC15M-ONNX`, `google/siglip2-base-patch16-224`, `onnx-community/siglip2-base-patch16-224-ONNX`, `nomic-ai/nomic-embed-vision-v1.5`, `jinaai/jina-clip-v1`, `jinaai/jina-clip-v2`, `onnx-community/embeddinggemma-2-ONNX` (https://huggingface.co/<id>)
15. Hugging Face: `facebook/dinov2-small` (Apache 2.0), `onnx-community/dinov2-small-ONNX`, `facebook/dinov3-vits16-pretrain-lvd1689m` (gated, `dinov3-license`), `onnx-community/dinov3-vits16-pretrain-lvd1689m-ONNX`
16. DINOv3 License, Meta: https://ai.meta.com/resources/models-and-libraries/dinov3-license/
17. Issue #11 provider criteria (project issue tracker)
18. timm model cards (Params, GMACs, image size): `timm/mobilenetv3_large_100.ra_in1k`, `timm/efficientnet_b0.ra_in1k`, `timm/vit_small_patch14_dinov2.lvd142m`, `timm/vit_small_patch16_dinov3.lvd1689m` (https://huggingface.co/<id>)
19. Radford et al., "Learning Transferable Visual Models From Natural Language Supervision" (CLIP), 2021: https://arxiv.org/abs/2103.00020
