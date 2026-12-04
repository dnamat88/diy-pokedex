"""The real Vision and PokeAPI adapters, against a local HTTP server.

Nothing here reaches the internet: a server on 127.0.0.1 records each request
and answers what the test tells it to. The live contract tests are in
``tests/test_live_contracts.py`` and are opt-in.
"""

import base64
import json
import logging
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from pokedex import config as config_module
from pokedex.adapters.download import HttpDownloader
from pokedex.adapters.pokeapi import HttpPokeAPI
from pokedex.adapters.vision import (
    HttpEmbedder,
    HttpVision,
    embedder_for,
    embedder_from_config,
    vision_from_config,
)
from pokedex.config import RecognitionConfig, VisionPreset
from pokedex.dex import Dex
from pokedex.ports import VisionError
from pokedex.recognition import Cause, Match, NoMatch, ScanFailure, recognise
from tests.conftest import ROOT
from tests.fakes import FakeCamera

# Invented secrets, plainly fake and unmistakable if they leak.
KEY = "INVENTED-KEY-FOR-TESTS"
ACCOUNT_ID = "INVENTED-ACCOUNT-FOR-TESTS"
ENV = {"CLOUDFLARE_API_TOKEN": KEY, "CLOUDFLARE_ACCOUNT_ID": ACCOUNT_ID, "OPENAI_API_KEY": KEY}
FRAME = b"\xff\xd8 an invented frame \xff\xd9"
PROMPT = "Which invented creature is this?"
REPLY = '{"species": "Mossling", "form": null, "confidence": 0.9}'


@dataclass
class Answer:
    status: int = 200
    body: bytes = b""
    delay_s: float = 0.0


@dataclass
class Server:
    """What the local server received, and what it answers next."""

    url: str
    answer: Answer = field(default_factory=Answer)
    requests: list[dict[str, Any]] = field(default_factory=list)

    def reply(self, text: str | None) -> None:
        self.answer = Answer(
            body=json.dumps({"choices": [{"message": {"content": text}}]}).encode()
        )


@pytest.fixture
def server() -> Iterator[Server]:
    state = Server(url="")

    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length) if length else b""
            state.requests.append(
                {"method": self.command, "path": self.path, "headers": self.headers, "body": body}
            )
            answer = state.answer
            time.sleep(answer.delay_s)
            # An error body that echoes the request, as some services do.
            payload = (
                answer.body
                or json.dumps(
                    {"echo": self.headers.get("Authorization"), "path": self.path}
                ).encode()
            )
            self.send_response(answer.status)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = _handle

        def log_message(self, *args: Any) -> None:  # keep test output quiet
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{httpd.server_address[1]}"
    thread = threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield state
    httpd.shutdown()
    httpd.server_close()


def shipped_recognition() -> RecognitionConfig:
    """The ``[recognition]`` section of the shipped ``config.example.toml``."""
    return config_module.load(ROOT / "config.example.toml").recognition


def local(preset: VisionPreset, server: Server) -> VisionPreset:
    """A shipped preset, pointed at the local server but keeping its URL's path."""
    path = preset.base_url.split("://", 1)[1].partition("/")[2]
    return replace(preset, base_url=f"{server.url}/{path}")


def vision(server: Server, preset_name: str, env: dict[str, str] = ENV, **kw: Any) -> HttpVision:
    return HttpVision(local(shipped_recognition().presets[preset_name], server), env, **kw)


def sent(server: Server) -> dict[str, Any]:
    (request,) = server.requests
    return json.loads(request["body"])


# --- Vision: the request each preset sends ------------------------------------


def test_the_free_preset_puts_the_account_id_in_the_url_and_turns_thinking_off(
    server: Server,
) -> None:
    server.reply(REPLY)
    assert vision(server, "free").ask([PROMPT, FRAME]) == REPLY
    (request,) = server.requests
    assert request["method"] == "POST"
    assert request["path"] == f"/client/v4/accounts/{ACCOUNT_ID}/ai/v1/chat/completions"
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    body = sent(server)
    assert body["model"] == "@cf/google/gemma-4-26b-a4b-it"
    assert body["chat_template_kwargs"] == {"enable_thinking": False}


def test_the_paid_preset_sends_no_thinking_switch(server: Server) -> None:
    server.reply(REPLY)
    assert vision(server, "paid").ask([PROMPT, FRAME]) == REPLY
    (request,) = server.requests
    assert request["path"] == "/v1/chat/completions"
    body = sent(server)
    assert body["model"] == "gpt-5-mini"
    assert "chat_template_kwargs" not in body


def test_the_frame_goes_as_a_data_url_next_to_the_prompt(server: Server) -> None:
    server.reply(REPLY)
    vision(server, "paid").ask([PROMPT, FRAME])
    (message,) = sent(server)["messages"]
    assert message["role"] == "user"
    text, image = message["content"]
    assert text == {"type": "text", "text": PROMPT}
    prefix = "data:image/jpeg;base64,"
    assert image["type"] == "image_url"
    assert image["image_url"]["url"].startswith(prefix)
    assert base64.b64decode(image["image_url"]["url"][len(prefix) :]) == FRAME


@pytest.mark.parametrize("preset", ["free", "paid"])
def test_config_selects_the_preset(server: Server, preset: str) -> None:
    shipped = shipped_recognition()
    config = replace(
        shipped,
        preset=preset,
        presets={name: local(p, server) for name, p in shipped.presets.items()},
    )
    server.reply(REPLY)
    vision_from_config(config, ENV).ask([PROMPT, FRAME])
    assert sent(server)["model"] == shipped.presets[preset].model


def test_a_preset_may_leave_out_the_thinking_switch() -> None:
    raw = {"base_url": "https://example.invalid/v1", "model": "m", "api_key_env": "K"}
    table = config_module._Table(raw, "recognition.presets.other.")
    assert config_module._flat(VisionPreset, table).disable_thinking is False


def test_a_thinking_switch_that_is_not_true_or_false_is_rejected() -> None:
    raw = {"base_url": "u", "model": "m", "api_key_env": "K", "disable_thinking": "yes"}
    table = config_module._Table(raw, "recognition.presets.other.")
    with pytest.raises(config_module.ConfigError, match="disable_thinking: expected true or false"):
        config_module._flat(VisionPreset, table)


# --- Vision: errors reach Recognition as the right Scan failure cause ----------


def recognise_frame(v: HttpVision, dex: Dex) -> Match | NoMatch:
    """Recognise ``FRAME``, as a fake camera Captures it, through the real Vision adapter."""
    camera = FakeCamera()
    camera.frame = FRAME
    return recognise(
        camera=camera,
        vision=v,
        embedder=None,
        dex=dex,
        threshold=0.6,
        margin_threshold=0.035,
        on_captured=lambda: None,
    )


def scan_failure(v: HttpVision, dex: Dex) -> ScanFailure:
    with pytest.raises(ScanFailure) as raised:
        recognise_frame(v, dex)
    return raised.value


def test_a_reply_goes_through_recognition(server: Server, dex: Dex) -> None:
    server.reply(REPLY)
    result = recognise_frame(vision(server, "free"), dex)
    assert isinstance(result, Match)
    assert result.dex_number == 42


@pytest.mark.parametrize(
    ("status", "cause"),
    [
        (401, Cause.KEY),
        (403, Cause.KEY),
        (402, Cause.QUOTA),
        (429, Cause.QUOTA),
        (400, Cause.UNKNOWN),
        (500, Cause.UNKNOWN),
        (503, Cause.UNKNOWN),
    ],
)
def test_an_error_status_becomes_its_cause(
    server: Server, dex: Dex, status: int, cause: Cause
) -> None:
    server.answer = Answer(status=status)
    assert scan_failure(vision(server, "free"), dex).cause == cause


@pytest.mark.parametrize(
    "body",
    [b"not json", b'{"choices": []}', b'{"error": "no choices"}', b"[1, 2]"],
    ids=["not-json", "no-choices", "no-choices-key", "not-an-object"],
)
def test_a_reply_of_the_wrong_shape_is_an_unknown_failure(
    server: Server, dex: Dex, body: bytes
) -> None:
    server.answer = Answer(body=body)
    assert scan_failure(vision(server, "paid"), dex).cause == Cause.UNKNOWN


@pytest.mark.parametrize("text", [None, "", "   "])
def test_an_empty_reply_is_an_unknown_failure(server: Server, dex: Dex, text: str | None) -> None:
    server.reply(text)
    assert scan_failure(vision(server, "free"), dex).cause == Cause.UNKNOWN


def test_no_server_is_a_network_failure(dex: Dex) -> None:
    preset = replace(shipped_recognition().presets["paid"], base_url="http://127.0.0.1:9/v1")
    assert scan_failure(HttpVision(preset, ENV), dex).cause == Cause.NETWORK


def test_a_timeout_is_a_network_failure(server: Server, dex: Dex) -> None:
    server.answer = Answer(delay_s=1.0)
    v = vision(server, "paid", timeout_s=0.1)
    assert scan_failure(v, dex).cause == Cause.NETWORK


@pytest.mark.parametrize(
    ("preset", "missing"),
    [
        ("free", "CLOUDFLARE_API_TOKEN"),
        ("free", "CLOUDFLARE_ACCOUNT_ID"),
        ("paid", "OPENAI_API_KEY"),
    ],
)
def test_a_missing_secret_is_a_key_failure_without_calling_the_service(
    server: Server, dex: Dex, preset: str, missing: str
) -> None:
    env = {name: value for name, value in ENV.items() if name != missing}
    failure = scan_failure(vision(server, preset, env), dex)
    assert failure.cause == Cause.KEY
    assert missing in str(failure.__cause__)
    assert server.requests == []


# --- Vision: secrets never reach the logs --------------------------------------


def test_the_key_and_account_id_never_reach_the_logs_or_errors(
    server: Server, dex: Dex, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    errors: list[BaseException] = []
    v = vision(server, "free")

    server.reply(REPLY)  # a success
    recognise_frame(v, dex)
    for answer in (Answer(status=401), Answer(status=500), Answer(body=b"not json")):
        server.answer = answer  # error bodies echo the key and the URL with the Account ID
        errors.append(scan_failure(v, dex))
    broken = replace(
        local(shipped_recognition().presets["free"], server),
        base_url="http://127.0.0.1:9/a/{account_id}",
    )
    errors.append(scan_failure(HttpVision(broken, ENV), dex))

    assert len(server.requests) == 4  # every call really reached the server
    assert caplog.records, "expected the adapter to log something"
    texts = [caplog.text]
    for error in errors:
        chain: BaseException | None = error
        while chain is not None:
            texts += [str(chain), repr(chain)]
            chain = chain.__cause__ or chain.__context__
    frame_b64 = base64.b64encode(FRAME).decode()
    for text in texts:
        assert KEY not in text
        assert ACCOUNT_ID not in text
        assert frame_b64 not in text
        assert "Mossling" not in text  # nor the model's reply


# --- PokeAPI -------------------------------------------------------------------


def test_pokeapi_fetches_a_resource_under_the_api_root(server: Server) -> None:
    server.answer = Answer(body=b'{"count": 3}')
    api = HttpPokeAPI(f"{server.url}/api/v2/")
    assert api.resource("pokemon-species?limit=1") == {"count": 3}
    (request,) = server.requests
    assert request["method"] == "GET"
    assert request["path"] == "/api/v2/pokemon-species?limit=1"
    assert request["headers"]["User-Agent"] == "diy-pokedex"


def test_pokeapi_fetches_artwork_bytes_from_a_full_url(server: Server) -> None:
    server.answer = Answer(body=b"\x89PNG invented")
    assert HttpPokeAPI().artwork(f"{server.url}/art/7.png") == b"\x89PNG invented"
    assert server.requests[0]["path"] == "/art/7.png"


@pytest.mark.parametrize(
    "answer",
    [Answer(status=404), Answer(status=429), Answer(body=b"<html>"), Answer(body=b"[]")],
    ids=["not-found", "too-many", "not-json", "not-an-object"],
)
def test_pokeapi_errors_are_oserrors(server: Server, answer: Answer) -> None:
    server.answer = answer
    with pytest.raises(OSError):
        HttpPokeAPI(server.url).resource("pokemon/1")


def test_pokeapi_without_a_server_is_an_oserror() -> None:
    with pytest.raises(OSError):
        HttpPokeAPI("http://127.0.0.1:9/").resource("pokemon/1")


# ── Downloader (setup's Voices) ──────────────────────────────────────────────


def test_the_downloader_streams_the_file_to_disk_and_reports_progress(
    server: Server, tmp_path: Path
) -> None:
    data = bytes(range(256)) * 1000  # 256 kB, so it arrives in several chunks
    server.answer = Answer(body=data)
    progress: list[tuple[int, int]] = []

    HttpDownloader().download(
        f"{server.url}/voices/invented.onnx",
        tmp_path / "v.onnx",
        lambda d, t: progress.append((d, t)),
    )

    assert (tmp_path / "v.onnx").read_bytes() == data
    assert len(progress) > 1 and progress[-1] == (len(data), len(data))
    assert server.requests[0]["path"] == "/voices/invented.onnx"
    assert server.requests[0]["headers"]["User-Agent"] == "diy-pokedex"


def test_a_missing_file_is_an_os_error(server: Server, tmp_path: Path) -> None:
    server.answer = Answer(status=404, body=b"Not Found")
    with pytest.raises(OSError):
        HttpDownloader().download(f"{server.url}/gone.onnx", tmp_path / "gone.onnx", None)


# --- Vision: a message of several pictures -------------------------------------


def test_the_parts_go_in_order_text_and_pictures(server: Server) -> None:
    server.reply(REPLY)
    second = b"\xff\xd8 another invented picture \xff\xd9"
    vision(server, "free").ask(["Reference 1: Mossling", second, "Photo:", FRAME, PROMPT])
    (message,) = sent(server)["messages"]
    kinds = [part["type"] for part in message["content"]]
    assert kinds == ["text", "image_url", "text", "image_url", "text"]
    pictures = [
        base64.b64decode(part["image_url"]["url"].partition(",")[2])
        for part in message["content"]
        if part["type"] == "image_url"
    ]
    assert pictures == [second, FRAME]
    assert message["content"][4] == {"type": "text", "text": PROMPT}


def test_a_timeout_is_flagged_as_one(server: Server) -> None:
    server.answer = Answer(delay_s=1.0)
    with pytest.raises(VisionError) as raised:
        vision(server, "paid", timeout_s=0.1).ask([PROMPT, FRAME])
    assert raised.value.status is None
    assert raised.value.timed_out


def test_a_refused_connection_is_not_a_timeout() -> None:
    preset = replace(shipped_recognition().presets["paid"], base_url="http://127.0.0.1:9/v1")
    with pytest.raises(VisionError) as raised:
        HttpVision(preset, ENV).ask([PROMPT, FRAME])
    assert raised.value.status is None
    assert not raised.value.timed_out


# --- The Embedder ---------------------------------------------------------------


def embedding_reply(numbers: object) -> bytes:
    return json.dumps({"result": {"data": [{"embedding": numbers}]}, "success": True}).encode()


def embedder(server: Server, env: dict[str, str] = ENV) -> HttpEmbedder:
    found = embedder_for(local(shipped_recognition().presets["free"], server), env)
    assert found is not None
    return found


def test_only_the_workers_ai_preset_has_an_embedder() -> None:
    presets = shipped_recognition().presets
    assert isinstance(embedder_for(presets["free"], ENV), HttpEmbedder)
    assert embedder_for(presets["paid"], ENV) is None


def test_config_gives_the_selected_presets_embedder() -> None:
    shipped = shipped_recognition()
    assert isinstance(embedder_from_config(replace(shipped, preset="free"), ENV), HttpEmbedder)
    assert embedder_from_config(replace(shipped, preset="paid"), ENV) is None


def test_the_embedder_sends_the_picture_to_the_embedding_model(server: Server) -> None:
    server.answer = Answer(body=embedding_reply([0.5, -1, 2.25]))
    assert embedder(server).embed(FRAME) == [0.5, -1.0, 2.25]
    (request,) = server.requests
    assert request["method"] == "POST"
    assert request["path"] == (
        f"/client/v4/accounts/{ACCOUNT_ID}/ai/run/@cf/google/embeddinggemma-2"
    )
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    (message,) = sent(server)["messages"]
    (picture,) = message["content"]
    assert picture["type"] == "image_url"
    assert base64.b64decode(picture["image_url"]["url"].partition(",")[2]) == FRAME


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        json.dumps({"result": {}}).encode(),
        embedding_reply([]),
        embedding_reply(["a", "b"]),
        embedding_reply([True, 1.0]),
        embedding_reply("1, 2"),
    ],
    ids=["not-json", "no-data", "empty", "text", "bools", "a-string"],
)
def test_an_embedding_reply_of_the_wrong_shape_is_a_vision_error(
    server: Server, body: bytes
) -> None:
    server.answer = Answer(body=body)
    with pytest.raises(VisionError):
        embedder(server).embed(FRAME)


@pytest.mark.parametrize("status", [401, 429, 500])
def test_an_embedding_error_status_is_a_vision_error_with_it(server: Server, status: int) -> None:
    server.answer = Answer(status=status)
    with pytest.raises(VisionError) as raised:
        embedder(server).embed(FRAME)
    assert raised.value.status == status


@pytest.mark.parametrize("missing", ["CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"])
def test_a_missing_secret_is_a_key_error_without_calling_the_embedding_model(
    server: Server, missing: str
) -> None:
    env = {k: v for k, v in ENV.items() if k != missing}
    with pytest.raises(VisionError) as raised:
        embedder(server, env).embed(FRAME)
    assert raised.value.status == 401
    assert server.requests == []


def test_the_embedder_keeps_the_key_and_account_id_out_of_logs_and_errors(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    texts: list[str] = []
    for answer in (Answer(status=401), Answer(body=b"not json")):
        server.answer = answer  # error bodies echo the key and the URL with the Account ID
        with pytest.raises(VisionError) as raised:
            embedder(server).embed(FRAME)
        texts += [str(raised.value), repr(raised.value)]
    texts.append(caplog.text)
    for text in texts:
        assert KEY not in text
        assert ACCOUNT_ID not in text
