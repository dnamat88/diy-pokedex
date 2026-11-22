"""Camera adapter: the Pi camera through picamera2.

picamera2 comes from Raspberry Pi OS (apt ``python3-picamera2``), not from pip:
the venv sees it through ``--system-site-packages``.
"""

import io

FRAME_SIZE = (1024, 768)  # plenty for Recognition, small enough to upload quickly


class PiCamera:
    def __init__(self) -> None:
        self._camera = None

    def start(self) -> None:
        from picamera2 import Picamera2

        camera = Picamera2()
        camera.configure(camera.create_still_configuration(main={"size": FRAME_SIZE}))
        camera.start()
        self._camera = camera

    def capture(self) -> bytes:
        if self._camera is None:
            raise RuntimeError("the camera was never started")
        frame = io.BytesIO()
        self._camera.capture_file(frame, format="jpeg")
        return frame.getvalue()
