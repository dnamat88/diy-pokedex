"""Vision over an OpenAI-compatible chat-completions API: plain HTTPS, no provider SDK.

Thin: it sends the Frame (as an ``image_url`` data URL) and the prompt the way
the preset in ``config.toml`` describes, and returns the reply text. Recognition
does everything else. Every failure becomes a ``VisionError`` whose status
Recognition maps to a Scan failure cause.

Secrets stay out of logs and error messages: the API key, the Account ID
(it is part of the Free preset's URL), the Frame and the reply are never
logged, and no error carries a response body (it may echo the request).
"""

import base64
import json
import logging
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

from pokedex.config import RecognitionConfig, VisionPreset
from pokedex.ports import VisionError

log = logging.getLogger(__name__)

TIMEOUT_S = 30.0
USER_AGENT = "diy-pokedex"
# A missing key is reported like the service refusing one, so it becomes the same
# Scan failure ("check the key") instead of a network error.
NO_CREDENTIALS = 401


class HttpVision:
    def __init__(
        self, preset: VisionPreset, env: Mapping[str, str], *, timeout_s: float = TIMEOUT_S
    ) -> None:
        self._preset = preset
        self._key = env.get(preset.api_key_env, "")
        self._account_id = env.get(preset.account_id_env, "") if preset.account_id_env else None
        self._timeout_s = timeout_s

    def ask(self, jpeg: bytes, prompt: str) -> str:
        preset = self._preset
        if not self._key:
            raise VisionError(NO_CREDENTIALS, f"{preset.api_key_env} is not set")
        base_url = preset.base_url
        if self._account_id is not None:
            if not self._account_id:
                raise VisionError(NO_CREDENTIALS, f"{preset.account_id_env} is not set")
            base_url = base_url.replace("{account_id}", self._account_id)
        request = urllib.request.Request(
            base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(request_body(preset, jpeg, prompt)).encode(),
            headers={
                "Authorization": f"Bearer {self._key}",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            },
            method="POST",
        )
        log.debug("Vision request to model %s", preset.model)
        status, body = self._send(request)
        return _reply_text(status, body)

    def _send(self, request: urllib.request.Request) -> tuple[int, bytes]:
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as e:
            e.close()  # the body is never read: it may echo the request
            log.warning("Vision request failed: HTTP %s", e.code)
            raise VisionError(e.code, str(e.reason)) from None
        except OSError as e:  # no network, DNS, TLS, timeout, dropped connection
            log.warning("Vision request failed: %s", type(e).__name__)
            raise VisionError(None, type(e).__name__) from None


def request_body(preset: VisionPreset, jpeg: bytes, prompt: str) -> dict[str, Any]:
    """The chat-completions request: the prompt and the Frame in one user message."""
    frame_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    body: dict[str, Any] = {
        "model": preset.model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": frame_url}},
                ],
            }
        ],
    }
    if preset.disable_thinking:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    return body


def _reply_text(status: int, body: bytes) -> str:
    try:
        text = json.loads(body)["choices"][0]["message"]["content"]
    except (ValueError, LookupError, TypeError):
        raise VisionError(status, "unexpected response shape") from None
    if not isinstance(text, str) or not text.strip():
        raise VisionError(status, "empty reply")
    return text


def vision_from_config(config: RecognitionConfig, env: Mapping[str, str]) -> HttpVision:
    """The Vision for the preset ``config.toml`` selects; secrets come from ``env``."""
    return HttpVision(config.presets[config.preset], env)
