"""Camera adapter: the Pi camera through picamera2.

picamera2 comes from Raspberry Pi OS (apt ``python3-picamera2``), not from pip:
the venv sees it through ``--system-site-packages``.

One configuration serves both uses, so a Press never waits for the camera to
switch mode: the main stream gives the Frames, a small "lores" stream (YUV420,
the only lores format a Pi 3B+ has) gives the Preview. Two buffers instead of
the still configuration's one keep a Capture at about 40 ms instead of 130 ms
on a Pi 3B+, with the same field of view and noise reduction (measured for #68).

A camera with autofocus (Camera Module 3) focuses continuously, as a phone
does, at its fast speed (the normal one eases in too slowly for a hand-held
device): the Preview shows it focusing, and a Press captures what is already
sharp, without waiting for a focus sweep. A fixed-focus camera (v2) skips it.
"""

import io

from PIL.Image import Image

from pokedex.screens import preview_from_yuv420

FRAME_SIZE = (1024, 768)  # plenty for Recognition, small enough to upload quickly
# Same 4:3 as the Frame. A width that is a multiple of 64 leaves no padding at the end of a row.
PREVIEW_SIZE = (320, 240)
BUFFERS = 2


class PiCamera:
    def __init__(self, preview_size: tuple[int, int]) -> None:
        """``preview_size``: the size of a Preview picture, the screens' glass
        (``screens.preview_size``)."""
        self._preview_size = preview_size
        self._camera = None

    def start(self) -> None:
        from picamera2 import Picamera2

        camera = Picamera2()
        camera.configure(
            camera.create_still_configuration(
                main={"size": FRAME_SIZE}, lores={"size": PREVIEW_SIZE}, buffer_count=BUFFERS
            )
        )
        camera.start()
        if "AfMode" in camera.camera_controls:
            from libcamera import controls

            focus = {"AfMode": controls.AfModeEnum.Continuous}
            if "AfSpeed" in camera.camera_controls:
                focus["AfSpeed"] = controls.AfSpeedEnum.Fast
            camera.set_controls(focus)
        self._camera = camera

    def capture(self) -> bytes:
        if self._camera is None:
            raise RuntimeError("the camera was never started")
        frame = io.BytesIO()
        self._camera.capture_file(frame, format="jpeg")
        return frame.getvalue()

    def preview(self) -> Image:
        if self._camera is None:
            raise RuntimeError("the camera was never started")
        planes = self._camera.capture_array("lores")
        width, height = PREVIEW_SIZE
        if planes.shape != (height * 3 // 2, width):
            raise RuntimeError(f"unexpected Preview layout {planes.shape}")
        return preview_from_yuv420(planes.tobytes(), width, height, self._preview_size)
