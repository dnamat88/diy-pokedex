"""Downloader adapter for setup: one file over HTTPS, streamed to disk.

Thin: setup decides what to fetch and checks the sha256 itself. The file is
written in chunks, so a 70 MB Voice never sits in memory whole.
"""

import urllib.request
from pathlib import Path

from pokedex.setup import DownloadProgress

USER_AGENT = "diy-pokedex"
TIMEOUT_S = 60.0  # per read, not for the whole file
CHUNK = 1 << 16


class HttpDownloader:
    def download(self, url: str, target: Path, on_progress: DownloadProgress | None) -> None:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            with target.open("wb") as f:
                while chunk := response.read(CHUNK):
                    f.write(chunk)
                    done += len(chunk)
                    if on_progress:
                        on_progress(done, total)
