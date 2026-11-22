"""PokeAPI over REST (never GraphQL, which allows only 100 calls an hour).

Thin: it fetches JSON resources and Artwork files. Prefetch paces the calls
and decides what to fetch. Every failure escapes as an ``OSError`` (an HTTP
error status, no network, a timeout, or a body that is not JSON), so Prefetch
stops and a rerun resumes.
"""

import json
import urllib.request
from typing import Any

BASE_URL = "https://pokeapi.co/api/v2/"
TIMEOUT_S = 30.0
USER_AGENT = "diy-pokedex"


class HttpPokeAPI:
    def __init__(self, base_url: str = BASE_URL, *, timeout_s: float = TIMEOUT_S) -> None:
        self._base_url = base_url.rstrip("/") + "/"
        self._timeout_s = timeout_s

    def resource(self, path: str) -> dict[str, Any]:
        body = self._get(self._base_url + path.lstrip("/"))
        try:
            resource = json.loads(body)
        except ValueError as e:
            raise OSError(f"PokeAPI {path}: the reply is not JSON") from e
        if not isinstance(resource, dict):
            raise OSError(f"PokeAPI {path}: the reply is not a JSON object")
        return resource

    def artwork(self, url: str) -> bytes:
        return self._get(url)

    def _get(self, url: str) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        # HTTPError and URLError are OSErrors already.
        with urllib.request.urlopen(request, timeout=self._timeout_s) as response:
            return response.read()
