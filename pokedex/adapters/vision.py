"""Vision and the Embedder over HTTPS: plain ``urllib``, no provider SDK.

Thin. ``HttpVision`` sends one message (text and JPEG pictures, in order) to an
OpenAI-compatible chat-completions API the way the preset in ``config.toml``
describes, and returns the reply text. ``HttpEmbedder`` sends one picture to
Workers AI's image embedding model and returns its numbers. Recognition does
everything else. Every failure becomes a ``VisionError`` whose status
Recognition maps to a Scan failure cause; a timeout is flagged ``timed_out``.

Only a Workers AI preset (the Free one) has an Embedder: its embedding model is
fixed here, not in ``config.toml``, so an installed device gets it with the code.

Secrets stay out of logs and error messages: the API key, the Account ID
(it is part of the Free preset's URL), the pictures and the reply are never
logged, and no error carries a response body (it may echo the request).
"""

import base64
import json
import logging
import re
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Any

from pokedex.config import RecognitionConfig, VisionPreset
from pokedex.ports import VisionError

log = logging.getLogger(__name__)

TIMEOUT_S = 30.0
USER_AGENT = "diy-pokedex"
# A missing key is reported like the service refusing one, so it becomes the same
# Scan failure ("check the key") instead of a network error.
NO_CREDENTIALS = 401
# Workers AI's image embedding model: 768 numbers a picture, about 0.04 Neurons.
EMBEDDING_MODEL = "@cf/google/embeddinggemma-2"
# A Workers AI chat-completions URL; its models run at ``…/ai/run/<model>`` beside it.
_WORKERS_AI = re.compile(r"/accounts/\{account_id\}/ai/v1/?$")


class _Http:
    """The preset's credentials, and one JSON POST with them."""

    def __init__(
        self, preset: VisionPreset, env: Mapping[str, str], *, timeout_s: float = TIMEOUT_S
    ) -> None:
        self._preset = preset
        self._key = env.get(preset.api_key_env, "")
        self._account_id = env.get(preset.account_id_env, "") if preset.account_id_env else None
        self._timeout_s = timeout_s

    def _base_url(self) -> str:
        """The preset's base URL with the Account ID in; raises if a secret is missing."""
        preset = self._preset
        if not self._key:
            raise VisionError(NO_CREDENTIALS, f"{preset.api_key_env} is not set")
        base_url = preset.base_url
        if self._account_id is not None:
            if not self._account_id:
                raise VisionError(NO_CREDENTIALS, f"{preset.account_id_env} is not set")
            base_url = base_url.replace("{account_id}", self._account_id)
        return base_url.rstrip("/")

    def _post(self, url: str, body: dict[str, Any], what: str) -> tuple[int, bytes]:
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._key}",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as e:
            e.close()  # the body is never read: it may echo the request
            log.warning("%s request failed: HTTP %s", what, e.code)
            raise VisionError(e.code, str(e.reason)) from None
        except OSError as e:  # no network, DNS, TLS, timeout, dropped connection
            reason = e.reason if isinstance(e, urllib.error.URLError) else e
            timed_out = isinstance(reason, TimeoutError)
            log.warning("%s request failed: %s", what, type(reason).__name__)
            raise VisionError(None, type(reason).__name__, timed_out=timed_out) from None


class HttpVision(_Http):
    def ask(self, parts: Sequence[str | bytes]) -> str:
        url = self._base_url() + "/chat/completions"
        log.debug("Vision request to model %s", self._preset.model)
        status, body = self._post(url, request_body(self._preset, parts), "Vision")
        return _reply_text(status, body)


class HttpEmbedder(_Http):
    def embed(self, jpeg: bytes) -> list[float]:
        url = self._base_url().removesuffix("/v1") + f"/run/{EMBEDDING_MODEL}"
        body = {"messages": [{"role": "user", "content": [_picture(jpeg)]}]}
        status, reply = self._post(url, body, "Embedding")
        return _embedding(status, reply)


def request_body(preset: VisionPreset, parts: Sequence[str | bytes]) -> dict[str, Any]:
    """The chat-completions request: the parts, in order, as one user message."""
    content = [
        {"type": "text", "text": part} if isinstance(part, str) else _picture(part)
        for part in parts
    ]
    message = {"role": "user", "content": content}
    body: dict[str, Any] = {"model": preset.model, "messages": [message]}
    if preset.disable_thinking:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    return body


def _picture(jpeg: bytes) -> dict[str, Any]:
    url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    return {"type": "image_url", "image_url": {"url": url}}


def _reply_text(status: int, body: bytes) -> str:
    try:
        text = json.loads(body)["choices"][0]["message"]["content"]
    except (ValueError, LookupError, TypeError):
        raise VisionError(status, "unexpected response shape") from None
    if not isinstance(text, str) or not text.strip():
        raise VisionError(status, "empty reply")
    return text


def _embedding(status: int, body: bytes) -> list[float]:
    try:
        numbers = json.loads(body)["result"]["data"][0]["embedding"]
    except (ValueError, LookupError, TypeError):
        raise VisionError(status, "unexpected response shape") from None
    if (
        not isinstance(numbers, list)
        or not numbers
        or not all(isinstance(n, int | float) and not isinstance(n, bool) for n in numbers)
    ):
        raise VisionError(status, "no embedding in the reply")
    return [float(n) for n in numbers]


def vision_from_config(config: RecognitionConfig, env: Mapping[str, str]) -> HttpVision:
    """The Vision for the preset ``config.toml`` selects; secrets come from ``env``."""
    return HttpVision(config.presets[config.preset], env)


def embedder_for(preset: VisionPreset, env: Mapping[str, str]) -> HttpEmbedder | None:
    """The Embedder for a preset: one for Workers AI, None for any other provider."""
    if not preset.account_id_env or not _WORKERS_AI.search(preset.base_url):
        return None
    return HttpEmbedder(preset, env)


def embedder_from_config(config: RecognitionConfig, env: Mapping[str, str]) -> HttpEmbedder | None:
    """The Embedder for the preset ``config.toml`` selects, if its provider has one."""
    return embedder_for(config.presets[config.preset], env)
