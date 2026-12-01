"""PROTOTYPE, throwaway, never merged.

Question (wayfinder ticket "Which models recognise Subjects well enough?"):
which vision model goes in each Recognition preset, Free = Cloudflare Workers AI
(non-Llama) and Paid = OpenAI?

Sends every photo in a PRIVATE folder (outside this repo) to each model through
the same OpenAI-compatible /chat/completions request, then compares correct
Matches, latency and cost per Scan. Also shows whether Cloudflare's
OpenAI-compatible endpoint accepts image input at all (errors are recorded).

Photo folder layout (never commit it):
    <photos>/labels.csv   columns: file,species,form,kind
                          species = the English Species name, or "none" for a
                          photo with no Subject; form = default | alolan |
                          galarian | hisuian | paldean | mega | gmax;
                          kind = toy | card | drawing | screen | other
    <photos>/*.jpg|png

Keys come from the environment or --env-file (a file outside the repo):
    CF_ACCOUNT_ID, CF_API_TOKEN, OPENAI_API_KEY

Run:
    python prototypes/vision_models/compare.py ~/private/scan-photos --env-file ~/private/vision.env
    python prototypes/vision_models/compare.py ~/private/scan-photos --limit 1   # smoke test

Results go to <photos>/results-<timestamp>.csv, outside the repo.
Stdlib only; Pillow is used to downscale to 1024 px if installed.
"""

import argparse
import base64
import csv
import io
import json
import os
import re
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path

PROMPT = """You are the recognition engine of a toy Pokédex. Look at the photo.
It may show a Pokémon as a plush or figure, a trading card, a child's drawing,
or a picture on a screen. Reply with ONLY this JSON, no prose:
{"subject": true|false, "species": "<English species name or null>",
 "dex": <National Pokédex number or null>,
 "form": "default|alolan|galarian|hisuian|paldean|mega|gmax",
 "confidence": <0.0-1.0>}
"subject" is false when no Pokémon is visible."""

# (provider, model, $ per M input, $ per M output, neurons per M in, neurons per M out)
# Cloudflare prices/neurons: developers.cloudflare.com/workers-ai/platform/pricing (read 2026-11-21).
# OpenAI prices: fill in from openai.com/api/pricing before trusting the cost column.
MODELS = [
    ("cloudflare", "@cf/mistralai/mistral-small-3.1-24b-instruct", 0.351, 0.555, 31876, 50488),
    # gemma-3-12b-it was removed from the catalog (403, code 5018); Gemma 4 price from the
    # account's models/search API (2026-11-22), neurons at the same $0.011 per 1,000 neurons.
    ("cloudflare", "@cf/google/gemma-4-26b-a4b-it", 0.100, 0.300, 9091, 27273),
    ("cloudflare", "@cf/qwen/qwen3.8-27b", 0.450, 3.200, 40909, 290909),
    ("openai", "gpt-5-mini", None, None, None, None),
    ("openai", "gpt-5-nano", None, None, None, None),
]
CF_FREE_NEURONS_PER_DAY = 10_000


def load_env_file(path):
    for line in Path(path).expanduser().read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"'))


def image_data_url(path):
    raw = path.read_bytes()
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(raw)).convert("RGB")
        img.thumbnail((1024, 1024))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        raw, mime = buf.getvalue(), "image/jpeg"
    except ImportError:
        pass
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


def endpoint(provider):
    if provider == "cloudflare":
        acct = os.environ["CF_ACCOUNT_ID"]
        return (
            f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/v1/chat/completions",
            os.environ["CF_API_TOKEN"],
        )
    return "https://api.openai.com/v1/chat/completions", os.environ["OPENAI_API_KEY"]


def ask(provider, model, data_url):
    url, key = endpoint(provider)
    body = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ],
    }
    if provider == "cloudflare":
        body["max_tokens"] = 300  # reasoning models on OpenAI reject max_tokens
        if "qwen3" in model or "gemma-4" in model:
            # Thinking is on by default: it eats the 300 tokens (empty reply) and costs ~8x neurons.
            body["chat_template_kwargs"] = {"enable_thinking": False}
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}",
                "latency": time.monotonic() - t0}
    except Exception as e:  # noqa: BLE001 - prototype
        return {"error": repr(e), "latency": time.monotonic() - t0}
    latency = time.monotonic() - t0
    text = resp["choices"][0]["message"].get("content") or ""
    usage = resp.get("usage") or {}
    m = re.search(r"\{.*\}", text, re.S)
    try:
        answer = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        answer = {}
    return {
        "latency": latency,
        "raw": text.strip().replace("\n", " ")[:200],
        "answer": answer,
        "in_tok": usage.get("prompt_tokens", 0),
        "out_tok": usage.get("completion_tokens", 0),
    }


def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def score(label, answer):
    expected = norm(label["species"])
    if expected == "none":
        return answer.get("subject") is False, answer.get("subject") is False
    # "Alolan <Species>" + form alolan is a right answer: drop the regional prefix before comparing.
    species = re.sub(r"^(alolan|galarian|hisuian|paldean|mega)\s+", "", str(answer.get("species") or ""), flags=re.I)
    species_ok = norm(species) == expected
    form_ok = species_ok and norm(answer.get("form") or "default") == norm(label["form"] or "default")
    return species_ok, form_ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("photos", type=Path)
    ap.add_argument("--env-file")
    ap.add_argument("--limit", type=int, default=0, help="only the first N photos")
    ap.add_argument("--only", help="substring filter on model id")
    args = ap.parse_args()
    if args.env_file:
        load_env_file(args.env_file)

    photos = args.photos.expanduser()
    labels = list(csv.DictReader((photos / "labels.csv").open()))
    if args.limit:
        labels = labels[: args.limit]
    models = [m for m in MODELS if not args.only or args.only in m[1]]

    rows = []
    for label in labels:
        data_url = image_data_url(photos / label["file"])
        for provider, model, *_ in models:
            res = ask(provider, model, data_url)
            sp_ok, form_ok = score(label, res.get("answer", {})) if "answer" in res else (False, False)
            row = {"file": label["file"], "kind": label["kind"], "expected": f'{label["species"]}/{label["form"]}',
                   "model": model, "species_ok": sp_ok, "form_ok": form_ok,
                   "latency_s": round(res["latency"], 2), "in_tok": res.get("in_tok", 0),
                   "out_tok": res.get("out_tok", 0),
                   "reply": " ".join((res.get("error") or res.get("raw", "")).split())}
            rows.append(row)
            mark = "OK " if form_ok else ("sp " if sp_ok else "XX ")
            print(f'{mark} {row["latency_s"]:5.1f}s {model:48} {row["expected"]:22} -> {row["reply"][:110]}')

    out = photos / f"results-{time.strftime('%Y%m%d-%H%M%S')}.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)

    print(f"\n{'model':48} {'species':>8} {'+form':>7} {'med s':>6} {'p90 s':>6} {'$/scan':>9} {'neur/scan':>9} {'free/day':>8} err")
    for provider, model, p_in, p_out, n_in, n_out in models:
        rs = [r for r in rows if r["model"] == model]
        ok = [r for r in rs if not r["reply"].startswith(("HTTP", "URLError", "TimeoutError"))]
        lat = sorted(r["latency_s"] for r in ok) or [0]
        tin = statistics.mean(r["in_tok"] for r in rs) if rs else 0
        tout = statistics.mean(r["out_tok"] for r in rs) if rs else 0
        cost = f"{(tin * p_in + tout * p_out) / 1e6:.5f}" if p_in is not None else "fill $"
        neur = (tin * n_in + tout * n_out) / 1e6 if n_in else None
        free = f"{CF_FREE_NEURONS_PER_DAY / neur:.0f}" if neur else "-"
        print(f"{model:48} {sum(r['species_ok'] for r in rs):>4}/{len(rs):<3} {sum(r['form_ok'] for r in rs):>3}/{len(rs):<3}"
              f" {statistics.median(lat):6.1f} {lat[int(0.9 * (len(lat) - 1))]:6.1f} {cost:>9}"
              f" {(f'{neur:.0f}' if neur else '-'):>9} {free:>8} {len(rs) - len(ok)}")
    print(f"\nFull results: {out}")


if __name__ == "__main__":
    main()
