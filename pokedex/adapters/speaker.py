"""Speaker adapter: plays raw PCM through ALSA's ``aplay`` (alsa-utils).

One ``aplay`` process per chunk, fed on its standard input; ``stop()`` ends it
at once. ``aplay`` keeps a one-second buffer, so a busy CPU does not stutter.
"""

import subprocess
import threading

from pokedex.ports import AudioChunk

BUFFER_US = 1_000_000


class AplaySpeaker:
    def __init__(self, device: str, *, command: str = "aplay") -> None:
        self._device = device
        self._command = command
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._stopped = False

    def play(self, chunk: AudioChunk) -> None:
        with self._lock:
            self._stopped = False
            process = subprocess.Popen(
                [
                    self._command,
                    "-q",
                    f"--device={self._device}",
                    "--file-type=raw",
                    "--format=S16_LE",
                    "--channels=1",
                    f"--rate={chunk.sample_rate}",
                    f"--buffer-time={BUFFER_US}",
                ],
                stdin=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self._process = process
        try:
            # Ignores a broken pipe: that is stop() ending aplay mid-chunk.
            _, errors = process.communicate(chunk.pcm)
        finally:
            with self._lock:
                self._process = None
                stopped = self._stopped
        if process.returncode != 0 and not stopped:
            detail = errors.decode(errors="replace").strip()
            raise OSError(f"aplay exited with {process.returncode}: {detail}")

    def stop(self) -> None:
        with self._lock:
            if self._process is not None:
                self._stopped = True
                self._process.terminate()
