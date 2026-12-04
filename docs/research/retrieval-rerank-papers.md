# What does the literature say about retrieve-then-rerank for naming a character and its Form?

> **Historical snapshot** from 2026-12-03, research for [#107](https://github.com/dnamat88/diy-pokedex/issues/107). The design it fed is proposed in [#110](https://github.com/dnamat88/diy-pokedex/issues/110), not decided yet. Outdated: the 21/27 below. With the photo placed last, as the position-bias papers suggest, the pick scored 22/27 and named a wrong Species far less often (see #110). Kept for the sources behind that design.

Research for issue #107. Facts and sources only, no decision. Sources were checked on 2026-12-03.

This is the companion to `form-retrieval.md`. That note covers *which* embedding model and API to use. This one covers *how* to use retrieval and the vision model together, from published papers. "Hybrid D" is the current design: the vision model's own guess (all Forms of its guessed Species) plus the embedding top-5 become up to 8 reference artworks, and the vision model picks the reference that matches the photo. On the owner's 27 test photos it scores 21/27 and 6/6 on regional Forms. "Mossling" is an invented Species; "a regional Form" stands for any regional variant.

Cost figures used below (from the issue and the companion note, not re-measured): a 6–8-image vision call ≈ 20 Neurons, a 1-image call ≈ 4, one image embedding ≈ 0.04, daily budget 10,000. Gemma 4 input is 9,091 Neurons per million tokens and output 27,273; at its default 280 tokens per image, one image ≈ 2.5 Neurons of input. [31][32]

## TL;DR

- **The overall shape of Hybrid D matches the published method.** RAR retrieves the top-k candidates with an embedding and lets a multimodal model rank them. It uses k = 5 by default, and accuracy moved only about 0.4 points for k = 3 to 7. Its model got *worse* at telling candidates apart as the list grew from 10 to 30. [1] Separately, vision-language models are much worse classifiers than the CLIP encoders inside them when asked open questions. [2] Both support "retrieve a short list, then ask the model to choose". Neither is evidence for our exact setup (photo of a toy, references are artworks).
- **One design detail may be wrong: where the photo sits in the request.** A CVPR 2025 paper finds that open-source multi-image models use the *later* images best and the first images worst (up to 13 points of accuracy at 20 images). Reordering alone changed 41.6% of one model's answers. [3] If the photo is the first image, try putting it last, or both first and last. Zero extra Neurons.
- **Shuffle-and-vote has real evidence, but only from text ranking.** Permutation self-consistency improved listwise ranking by 7–18% for GPT-3.5. [4] Each extra vote costs one more full call (≈ 20 Neurons), so it fits best as a "second opinion" used only when a cheap signal says "unsure".
- **A free confidence signal already exists: the embedding's top-1 vs top-2 margin, and whether the vision model's guess agrees with retrieval.** The classic ratio test rejects 90% of false matches while losing under 5% of correct ones (local image features, not whole-image embeddings). [20] Using such a signal to skip the expensive call, or to say "not sure", is selective prediction. [21] It needs only the 27 photos to tune, and costs 0 Neurons.
- **Gallery augmentation has no direct primary evidence for frozen API embeddings.** The nearest evidence: averaging 80 text prompts per class in CLIP's embedding space added 3.5% on ImageNet [10]; pasting objects on random backgrounds helps *training* detectors [11]; one-studio-image-per-product grocery recognition is the closest published setting, but its fix was a trained model. [12] It is cheap to test offline (≈ 51 Neurons per extra view of every artwork, once).
- **Query expansion and k-reciprocal re-ranking assume many correct gallery images per query** (52 on average in the αQE paper's Oxford benchmark). [14][15] Our gallery has *one* image per Form, so these are a poor fit unless the gallery is augmented.
- **Hubness fixes (CSLS, QB-Norm) are free on the Pi, but evidence is from other domains:** +4.5 R@1 for CLIP text-to-image, only +0.3–0.4 for image-to-image. [16][17]
- **No primary source was found on trading-card recognition, figurine or plush-toy recognition against official artwork.** Cartoon-character datasets exist but use trained models. [27][28]

## 1. Retrieve-then-rerank with a multimodal model

### RAR: Retrieving And Ranking augmented MLLMs [1]

**What it is.** An embedding model (CLIP) builds a memory of image or class embeddings. For each query it retrieves the top-k classes, and a multimodal LLM (MLLM: an LLM that also reads images) ranks them and gives the final answer. The ranking prompt lists the k candidate *names as text* ("Here are the optional categories: {categories}") next to the query image. The paper does not describe showing candidate *images* to the model. This is the main difference from Hybrid D, which shows reference artworks.

**Evidence.**
- Default k = 5. The k ablation (k = 3–7, four datasets) moved the average between 84.76 and 85.19: insensitive to k in that range.
- MLLM discrimination fell as the candidate list grew from 10 to 30 (Caltech101, Flowers102; their Fig. 9).
- 4-shot classification, CLIP nearest-neighbour vs RAR (LLaVA-1.5): average 57.0 → 63.2. Stanford Cars 49.2 → 54.4, Oxford Pets 55.6 → 60.9. **Flowers102 dropped 84.5 → 80.4**: reranking can hurt where retrieval is already good.
- Fine-tuning the MLLM for ranking beat in-context prompting (Qwen-VL 82.7 vs 78.7 average). We cannot fine-tune a hosted model.
- No ablation on candidate order.

**Fit for us.** Confirms the shape of Hybrid D and the candidate count (≤ 8 is in the safe zone, 10+ is where it degraded). The Flowers drop is a warning: when retrieval is confidently right, the reranker can overrule it (see §4). One cheap idea from RAR: put each reference's **name under or next to it** (text label), so the model can use what it knows about the name as well as the picture. 0 extra Neurons beyond a few text tokens.

### Vision-language models as classifiers [2]

Zhang et al. (NeurIPS 2024) find that GPT-4V, LLaVA and others "significantly underperform CLIP" on standard classification, although many use CLIP as their vision encoder. They trace it mainly to data: the information is in the model, but decoding it needs enough training examples of that class. **Fit for us:** explains why "VLM alone" scores 11–13/27 and embedding top-1 scores 15–17/27, and supports giving the VLM a short list instead of an open question. Evidence is on standard photo benchmarks, not toys.

### Visual RAG and MLLM re-rankers [8][29][30]

- *Visual RAG* (Bonomo & Bianco, 2025, arXiv preprint): retrieve labelled example images and put them in the prompt as in-context examples. About +2% on average vs many-shot in-context learning while using about 23% of the examples. [8] Close to what Hybrid D does.
- *LamRA* (2024, arXiv preprint) trains an MLLM for both pointwise (one candidate at a time) and listwise (all at once) reranking; the abstract gives no numbers. [30]
- *Tip-Adapter* (ECCV 2022) is the training-free "cache" version for CLIP: store few-shot image embeddings and blend their similarity with the zero-shot score. [29] This is what our embedding top-k already is, for one shot per class.

**Fit for us:** none of these changes the design. They are weak extra evidence that "retrieved labelled examples in the prompt" works.

### Order and position bias in multi-image prompts [3][31]

**What it is.** Tian et al. (CVPR 2025) measure accuracy by which slot an image occupies. Open-source models (OpenFlamingo, Idefics2, LLaVA-NeXT-Interleave) are best with images *late* in the sequence and worst early. GPT-4o is best at the start and end, worst in the middle.

**Evidence.** OpenFlamingo, 20 images: 36.8% when the key image is first vs 50.2% when last. Idefics2 on BLINK: answers changed between the best and worst orderings in 41.55% of cases, down to 12.36% with their fix (SoFA, which edits the model's attention: not possible through an API). Gemma was not tested. The Gemma 4 model card separately recommends putting images *before* the text. [31]

**Fit for us.** Highest gain per Neuron of anything in this note if it applies to Gemma 4: reordering is free. Test: photo first vs photo last vs photo first *and* last (one extra image ≈ 2.5 Neurons), all images before the question text. Also present references in a random order every Scan so that no Form is always in the same slot. The 3-shuffle vote result ("inconclusive") is consistent with a position effect being real but noisy.

### Listwise vs pairwise, and voting [4][5]

- *Permutation self-consistency* (Tang et al., NAACL 2024): shuffle the candidate list several times, rank each time, aggregate. +7–18% for GPT-3.5 and +8–16% for LLaMA-2-70B on list-ranking tasks (text). [4]
- *Pairwise ranking prompting* (Qin et al., NAACL 2024): compare two candidates at a time; a 20B model beat GPT-4-based listwise ranking on TREC-DL. [5] Needs many calls per query.

**Fit for us.** Pairwise needs at least k−1 calls (7 × ~7.5 Neurons for 1 photo + 2 references ≈ 50 Neurons): too expensive for every Scan. Permutation voting costs one full call per extra vote (≈ 20 Neurons). Use it only when a cheap signal says "unsure" (§4), and reuse the shuffles to cancel position bias.

### One grid image vs separate images [6][7][9]

- *IG-VLM* (Kim et al., 2024, arXiv preprint): put video frames in one grid image; a single VLM beat video-specific models on 9 of 10 video QA benchmarks. [6]
- *Set-of-Mark* (Yang et al., 2023, arXiv preprint): draw numbered marks on image regions so the model can refer to them; GPT-4V with marks beat a fine-tuned model on RefCOCOg. [7]
- *BLINK* (Fu et al., ECCV 2024): on tasks like visual correspondence and multi-view reasoning, GPT-4V scored 51.3% vs humans 95.7%. [9] Close visual comparison between images is a known weak spot.

**Fit for us.** A labelled grid (references numbered 1–8 in one image) plus the photo would be 2 images instead of 9: input cost falls from about 20 to about 6–8 Neurons. The risk: each reference gets fewer pixels, and Form differences can be small. Colour differences should survive down-scaling better than small markings. No paper tests grids for fine-grained identity. Worth one test because it would cut the main per-Scan cost by more than half.

## 2. Closing the artwork → photo gap with a frozen embedding

The embedding model is a fixed API. Everything here works on the *vectors* or on the *images we send*, not on the model.

### Gallery augmentation (extra views per artwork) [10][11][12]

**What it is.** At Prefetch, render each artwork several ways (smaller, on a table-like or noisy background, blurred, colour-jittered, perspective-warped, with a fake card frame), embed each, and keep several vectors per Form. At Scan time, score each Form by the maximum (or mean) similarity over its views.

**Evidence (all indirect).**
- CLIP averaged the text embeddings of 80 prompts per class ("a photo of a big {label}", "a photo of a small {label}" …) and gained 3.5% on ImageNet. Averaging was done "over the embedding space … so that the compute cost of the ensemble is the same as using a single classifier". [10] This is the text-side twin of a multi-view gallery.
- *Cut, Paste and Learn* (ICCV 2017): pasting object cut-outs on random backgrounds gave >21% relative gain for *training* instance detectors. [11]
- Grocery recognition with one studio image per product vs shop-shelf photos is the closest published setting. Tonioni & Di Stefano closed the gap with a GAN and a trained embedding, not with a frozen one. [12]
- **No primary source tests synthetic gallery views with a frozen API embedding.** Weak evidence.

**Fit for us.** Prefetch: about 51 Neurons per view per full gallery (1,275 × 0.04), so 8 views ≈ 410 Neurons, once. Per Scan: 0 Neurons. Pi storage/RAM: 1,275 × 8 × 768 floats × 4 bytes ≈ 31 MB; at 256 dimensions in float16 ≈ 5 MB. Cosine search over ~10,000 vectors is milliseconds. Rendering the views is a Prefetch-time job (Pillow). Expected gain: moderate on top-1, smaller on top-8 (already 24/27). Can be tested fully offline with the 27 photos. Keep the original artwork view too, and compare max-over-views with mean-over-views.

### Test-time augmentation and multi-crop fusion [13][18]

Already partly done: fusing the VLM's subject box with the full photo took top-1 from 15 to 18. Shanmugam et al. (ICCV 2021) show that simple averaging over augmentations can turn many correct predictions into wrong ones, even when the total goes up. [13] Zhang et al. (ICLR 2025) show that MLLM accuracy depends causally on how large the subject is in the image, and that cropping to where the model looks helps small details. [18] **Fit for us:** each extra query view costs 0.04 Neurons. The box crop is the one with evidence; a horizontal flip of the crop is a cheap extra (toys face either way; artworks have one pose). Sending the *crop* instead of the full photo to the picking call is supported by [18] and costs nothing extra.

### Query expansion, database-side augmentation, k-reciprocal re-ranking [14][15]

- *αQE* (Radenović et al., TPAMI 2018): replace the query by a weighted average of itself and its top neighbours, weight = similarity^α; they set α = 3 and 50 neighbours. On their benchmarks a query has on average 52 (Oxford) or 163 (Paris) correct images. [14] DBA does the same for each gallery item.
- *k-reciprocal re-ranking* (Zhong et al., CVPR 2017): re-score with the overlap between neighbour sets; designed for person re-identification, where many gallery photos show the same person. [15]

**Fit for us: poor.** All three assume several correct gallery images per query. With one artwork per Form, averaging in the top neighbours mostly mixes in *other* characters (the evolution-line confusion would get worse). They only become meaningful with an augmented gallery, and even then they mainly reinforce the same artwork. 0 Neurons, but low expected gain; low priority.

### Hubness reduction: centring, CSLS, QB-Norm [16][17][26]

**What it is.** In high-dimensional spaces some gallery items ("hubs") are the nearest neighbour of far too many queries. A pink, round character could be such a hub. CSLS (Conneau et al., ICLR 2018) scores a pair as 2·cos(x, y) − r_T(x) − r_S(y), where r is the mean cosine to the K nearest neighbours on each side. [16] QB-Norm (Bogolin et al., CVPR 2022) normalises with a "query bank" of example queries. [17]

**Evidence.** CSLS raised word-translation P@1 over plain nearest neighbour in every pair (e.g. 69.8 → 75.7 en-es without supervision). [16] QB-Norm: +4.5 R@1 for CLIP text-to-image on COCO, but only +0.3 and +0.4 for image-to-image (CUB-200, Online Products). A query bank from a distant domain made the simpler variants *worse* than no normalisation. [17] Mind the Gap (NeurIPS 2022) shows image and text embeddings sit in separate cones of a shared space, so mixing text and image vectors needs care. [26]

**Fit for us.** The gallery-side term r_S(y) (how crowded the neighbourhood of each artwork is, measured against *photo-like* queries) can be computed once at Prefetch; per Scan it is a subtraction. 0 Neurons, negligible RAM. A query bank needs photo-like queries: the augmented gallery views from above could serve, but with only 27 real photos the risk of tuning to the test set is high. Subtracting the gallery mean vector before cosine (centring) is the simplest variant. Expected gain: small, uncertain. Directly targets the "pink toy taken for a pink character" error type.

## 3. Localisation and trading cards

### Subject box before embedding [18]

Already tested (VLM box: top-1 15 → 18). The box comes from a VLM call that Hybrid D makes anyway. Saliency models on the Pi were not researched here.

### Trading cards: detect, crop art, read the printed name [19]

**No primary source on trading-card recognition was found.** What exists:
- OCRBench (Liu et al., 2023/2024): large multimodal models are weak at "multilingual text, handwritten text, non-semantic text". [19] Japanese card names are a risk for a mid-size model.
- Matching a read name against the Dex's own name list in all its stored languages is plain string matching (exact, then fuzzy, with kana/width normalisation for Japanese). No embedding needed. A text embedding of the name is possible with the same API, but names are short invented words and fuzzy string matching is the more direct tool. Not tested in any paper found.

**Fit for us.** Ask the *first* (guess) call to also return "card: yes/no, printed name as written". 0 extra images, a few output tokens (< 1 Neuron). If the name matches a Dex name, add that Species' Forms to the candidates. Targets the two Japanese-card misses. Card art is a stylised render, often close to official art, so cropping the art box (VLM box) should also help retrieval.

## 4. Confidence gating and selective prediction [20][21][22][23]

**What it is.** Answer only when a cheap signal says the answer is likely right; otherwise spend more (a second call or a vote) or say "not sure".

**Evidence.**
- *Ratio test* (Lowe, IJCV 2004): reject a match when nearest / second-nearest distance > 0.8; "eliminates 90% of the false matches while discarding less than 5% of the correct matches" (local SIFT features). [20] The analogue for us is the cosine margin between the top-1 Species and the next *different* Species.
- *Reliable VQA* (Whitehead et al., ECCV 2022): with softmax-confidence abstention, VQA models answered under 7.5% of questions at 1% risk. A learned selector raised coverage at 1% risk from 6.8% to 15.6%. [21] Lesson: a single model's confidence is a weak gate; a separate signal does better.
- *Self-consistency* (Wang et al., ICLR 2023): sample several answers, take the majority; +17.9% on GSM8K (text reasoning). [22]
- *Verbalised confidence* (Tian et al., EMNLP 2023): for RLHF-tuned chat models, a confidence the model *states* was better calibrated than its token probabilities, often halving calibration error. [23] Text-only models; not shown for VLMs.

**Fit for us.** Three free signals: (a) embedding margin, (b) does the VLM's own guess agree with embedding top-1, (c) the picking call's stated confidence. Possible uses: skip the picking call when (a) is large and (b) agrees (saves ≈ 20 Neurons on those Scans), or spend a second shuffled vote only when they disagree. With 27 photos, a threshold can be read off a coverage-vs-accuracy curve, but it will be noisy: treat any threshold as provisional.

## 5. Prompting a mid-size VLM for fine distinctions [24][25][1]

- *Classification by description* (Menon & Vondrick, 2022, arXiv preprint): an LLM writes visual descriptors per class ("to find a tiger, look for its stripes; its claws …") and CLIP scores them. Better accuracy under distribution shift and readable reasons; the abstract gives no headline number. [24]
- *Finer* (Kim & Ji, EMNLP 2024): instruction-tuned VLMs do badly on fine-grained categories (LLaVA-1.5 down 65.58 exact-match points on Stanford Dogs), and struggle to name the *attributes* that separate a concept. They tie this to a gap between how the same concept is represented as text and as image. [25]

**Fit for us.** Generate once, offline, a short "how to tell apart" line per Form, *contrasted with its siblings* ("Mossling, regional Form: white fur, blue eyes, ice crystals on the tail; the default Form is green"). Store it with the Entry. At Scan time, put the lines for the candidates into the picking prompt, next to each reference. Per Scan: about 150–250 extra text tokens ≈ 1.5–2.5 Neurons. One-time cost: one 1–2-image call per Form plus ~150 output tokens ≈ 6–7 Neurons each. For all 1,275 Forms ≈ 8,000+ Neurons (most of a day); restricted to Species with more than one Form and to close evolution lines, a fraction of that, spread over days. Targets the two remaining error types (near-duplicate variants, evolution confusion). Evidence is indirect (CLIP descriptors; a diagnosis paper); gain uncertain.

**Attribute-first answer.** Asking the picking call to first list 3 visible features of the photo (colours, markings), then choose, is a light form of the same idea. It costs output tokens (≈ 50 tokens ≈ 1.4 Neurons). No paper found that measures this for multi-image picking.

## 6. Toys, figurines, plush and cartoon characters [27][28]

- *DAF:re* (Rios et al., 2021, arXiv preprint): ~500K images, 3,000+ anime characters, long-tailed; trained ResNets and ViTs. [27]
- *iCartoonFace* (Zheng et al., 2019/2020, arXiv preprint): 389,678 images of 5,013 cartoon characters, with near-duplicates and appearance changes; uses domain adaptation from human faces. [28]

Both are *training* datasets for drawings, not photos of physical merchandise. **No primary source on recognising toys, figurines or plush against official artwork was found.** Our 27-photo set is, as far as this search found, a novel test.

## Techniques to try next, by expected gain per Neuron

"Test" means on the 27-photo set. Replays that only need embeddings cost 27 × 0.04 ≈ 1 Neuron. A full Hybrid D pass is ≈ 27 × 24 ≈ 650 Neurons.

| Rank | Technique | Evidence | Per-Scan cost | One-time cost | Pi impact | How to test |
|---|---|---|---|---|---|---|
| 1 | **Photo position**: photo last (or first and last), images before text, references in random order, name label per reference | Position bias in open-source multi-image models, up to 13 pts [3]; names in RAR prompt [1]; Gemma card [31] | 0 (+2.5 if photo repeated) | 0 | none | Re-run D with each layout; compare against 21/27, and count answer flips |
| 2 | **Confidence gate** from embedding margin + guess/retrieval agreement | Ratio test [20]; selective prediction [21]; RAR's Flowers drop [1] | saves ≈ 20 on confident Scans | 0 | none | From existing D logs: accuracy vs coverage curve; how many of 27 skip the pick and stay correct |
| 3 | **Gallery augmentation** (≈ 8 rendered views per artwork, max-over-views) + flipped crop query | CLIP prompt ensemble +3.5% [10]; cut-paste [11]; weak | +0.04 per extra query view | ≈ 410 Neurons (8 views) | ≈ 5–31 MB vectors; render at Prefetch | Offline: top-1 and top-8 vs current 15–18 / 24 |
| 4 | **Card path**: guess call also returns the printed name; fuzzy match against the Dex's multilingual names | No direct paper; OCR weakness in multilingual text [19] | < 1 | 0 | none | The card photos only; check the two Japanese-card misses |
| 5 | **Contrastive per-Form "how to tell apart" lines** in the picking prompt | Descriptors [24]; attribute gap [25]; indirect | ≈ 1.5–2.5 | a few thousand Neurons (multi-Form Species only), spread over days | a few hundred KB of text | Re-run D with lines; watch the near-duplicate and evolution errors |
| 6 | Labelled grid montage instead of 8 separate references | IG-VLM [6], Set-of-Mark [7]; not fine-grained | cuts ≈ 20 → ≈ 6–8 | 0 | Pillow montage per Scan (light) | Re-run D with a grid; accept if ≥ 20/27 |
| 7 | Hubness correction (centring or gallery-side CSLS) | +0.3–4.5 R@1 elsewhere [16][17] | 0 | 0 | negligible | Offline top-1/top-8; check the pink-toy error |
| 8 | Shuffled vote only when gated "unsure" | Permutation self-consistency [4] | +20 per vote, on unsure Scans | 0 | none | Only after rank 2 exists |
| — | Query expansion / DBA / k-reciprocal | Assume many correct gallery images [14][15] | 0 | 0 | small | Not recommended unless rank 3 is adopted |
| — | Pairwise tournaments | [5] | ≈ 50+ | 0 | none | Too expensive |

## What might be wrong in the current design

1. **Photo slot.** If the photo is the first image, published results say open-source multi-image models use the first image worst. [3] Unverified for Gemma 4.
2. **Always reranking.** RAR's reranker made a strong retriever worse on one dataset. [1] Hybrid D always lets the VLM overrule retrieval; a gate (rank 2) would test whether that costs correct answers.
3. **Separate guess call.** The first call (≈ 4 Neurons) exists to bring in all Forms of the guessed Species. An alternative with no published test: expand the embedding top-k to *all Forms of each retrieved Species*. Retrieval already has the right answer in its top 8 for 24/27. The guess call would then only be needed for the box and the card name. Worth checking on the logged runs: how many of the 21 correct answers came *only* from the guess.

## Sources

1. Liu, Sun, Zang, Li, Zhang, Dong, Xiong, Lin, Wang, "RAR: Retrieving And Ranking Augmented MLLMs for Visual Recognition", arXiv preprint 2024 (v2 2026): https://arxiv.org/abs/2403.13805
2. Zhang, Unell, Wang, Ghosh, Su, Schmidt, Yeung-Levy, "Why are Visually-Grounded Language Models Bad at Image Classification?", NeurIPS 2024: https://arxiv.org/abs/2405.18415
3. Tian, Zou, Yang, Zhang, "Identifying and Mitigating Position Bias of Multi-image Vision-Language Models", CVPR 2025: https://arxiv.org/abs/2503.13792
4. Tang, Zhang, Ma, Lin, Ture, "Found in the Middle: Permutation Self-Consistency Improves Listwise Ranking in Large Language Models", NAACL 2024: https://arxiv.org/abs/2310.07712
5. Qin et al., "Large Language Models are Effective Text Rankers with Pairwise Ranking Prompting", NAACL 2024 (Findings): https://arxiv.org/abs/2306.17563
6. Kim, Choi, Lee, Rhee, "An Image Grid Can Be Worth a Video: Zero-shot Video Question Answering Using a VLM", arXiv preprint 2024: https://arxiv.org/abs/2403.18406
7. Yang, Zhang, Li, Zou, Li, Gao, "Set-of-Mark Prompting Unleashes Extraordinary Visual Grounding in GPT-4V", arXiv preprint 2023: https://arxiv.org/abs/2310.11441
8. Bonomo, Bianco, "Visual RAG: Expanding MLLM visual knowledge without fine-tuning", arXiv preprint 2025: https://arxiv.org/abs/2501.10834
9. Fu et al., "BLINK: Multimodal Large Language Models Can See but Not Perceive", ECCV 2024: https://arxiv.org/abs/2404.12390
10. Radford et al., "Learning Transferable Visual Models From Natural Language Supervision" (CLIP), ICML 2021, "Prompt engineering and ensembling": https://arxiv.org/abs/2103.00020
11. Dwibedi, Misra, Hebert, "Cut, Paste and Learn: Surprisingly Easy Synthesis for Instance Detection", ICCV 2017: https://arxiv.org/abs/1708.01642
12. Tonioni, Di Stefano, "Domain invariant hierarchical embedding for grocery products recognition", arXiv preprint 2019: https://arxiv.org/abs/1902.00760
13. Shanmugam, Blalock, Balakrishnan, Guttag, "Better Aggregation in Test-Time Augmentation", ICCV 2021: https://arxiv.org/abs/2011.11156
14. Radenović, Tolias, Chum, "Fine-tuning CNN Image Retrieval with No Human Annotation", TPAMI 2018 (αQE, Fig. 10): https://arxiv.org/abs/1711.02512
15. Zhong, Zheng, Cao, Li, "Re-ranking Person Re-identification with k-reciprocal Encoding", CVPR 2017: https://arxiv.org/abs/1701.08398
16. Conneau, Lample, Ranzato, Denoyer, Jégou, "Word Translation Without Parallel Data", ICLR 2018 (CSLS, Eq. 6, Table 1): https://arxiv.org/abs/1710.04087
17. Bogolin, Croitoru, Jin, Liu, Albanie, "Cross Modal Retrieval with Querybank Normalisation", CVPR 2022: https://arxiv.org/abs/2112.12777
18. Zhang, Khayatkhoei, Chhikara, Ilievski, "MLLMs Know Where to Look: Training-free Perception of Small Visual Details with Multimodal LLMs", ICLR 2025: https://arxiv.org/abs/2502.17422
19. Liu et al., "OCRBench: On the Hidden Mystery of OCR in Large Multimodal Models", arXiv 2023 (v7 2024): https://arxiv.org/abs/2305.07895
20. Lowe, "Distinctive Image Features from Scale-Invariant Keypoints", IJCV 60(2), 2004, keypoint matching section: https://www.cs.ubc.ca/~lowe/papers/ijcv04.pdf
21. Whitehead, Petryk, Shakib, Gonzalez, Darrell, Rohrbach, Rohrbach, "Reliable Visual Question Answering: Abstain Rather Than Answer Incorrectly", ECCV 2022: https://arxiv.org/abs/2204.13631
22. Wang et al., "Self-Consistency Improves Chain of Thought Reasoning in Language Models", ICLR 2023: https://arxiv.org/abs/2203.11171
23. Tian et al., "Just Ask for Calibration: Strategies for Eliciting Calibrated Confidence Scores from Language Models Fine-Tuned with Human Feedback", EMNLP 2023: https://arxiv.org/abs/2305.14975
24. Menon, Vondrick, "Visual Classification via Description from Large Language Models", arXiv preprint 2022: https://arxiv.org/abs/2210.07183
25. Kim, Ji, "Finer: Investigating and Enhancing Fine-Grained Visual Concept Recognition in Large Vision Language Models", EMNLP 2024: https://arxiv.org/abs/2402.16315
26. Liang, Zhang, Kwon, Yeung, Zou, "Mind the Gap: Understanding the Modality Gap in Multi-modal Contrastive Representation Learning", NeurIPS 2022: https://arxiv.org/abs/2203.02053
27. Rios, Cheng, Lai, "DAF:re: A Challenging, Crowd-Sourced, Large-Scale, Long-Tailed Dataset For Anime Character Recognition", arXiv preprint 2021: https://arxiv.org/abs/2101.08674
28. Zheng et al., "Cartoon Face Recognition: A Benchmark Dataset", arXiv preprint 2019 (v3 2020): https://arxiv.org/abs/1907.13394
29. Zhang et al., "Tip-Adapter: Training-free Adaption of CLIP for Few-shot Classification", ECCV 2022: https://arxiv.org/abs/2207.09519
30. Liu et al., "LamRA: Large Multimodal Model as Your Advanced Retrieval Assistant", arXiv preprint 2024: https://arxiv.org/abs/2412.01720
31. Gemma 4 model card, Google (images before text; 70–1,120 visual tokens per image): https://gemma.ai/models/gemma-4/model-card/
32. Companion note `docs/research/form-retrieval.md` (Workers AI prices, embedding cost per image)
