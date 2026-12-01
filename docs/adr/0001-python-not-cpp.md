# v2 is written in Python, not C++

v2 is written in Python 3.13: the version shipped with Raspberry Pi OS (Trixie), installed in a venv. The repo contains no C or C++ of its own. Libraries with native cores (onnxruntime, numpy, picamera2) are fine.

C++ was seriously considered, because LLMs are said to write C and C++ especially well. We rejected it for four reasons (the research behind them, with sources: [language-fit](../research/language-fit.md)):

- **Review.** All code is written by an AI and reviewed by a maintainer who is not a professional programmer. Review is of *behaviour*: tests on the PC against hardware fakes, then the physical check on the device. Memory errors and undefined behaviour in C++ escape both kinds of check. The argument that "LLMs write great C" assumes an expert reads every line. Python does not have that class of bug.
- **Speed.** There is no measurable gain on this device. Piper (onnxruntime), camera capture and image decoding are already native code under Python. Piper runs at RTF ≈ 1.0 on the Pi 3B+ ([#10](https://github.com/dnamat88/diy-pokedex/issues/10)). The 10 s startup of v1 came from importing the Gemini SDK, not from Python itself ([#2](https://github.com/dnamat88/diy-pokedex/issues/2)).
- **Libraries.** Python has maintained libraries for every part: picamera2, an HTTP client for the OpenAI-compatible vision API, MIT ST7789 drivers, gpiozero/libgpiod and piper-tts wheels. C++ would need raw libcamera (no stable ABI), hand-written REST calls and a hand-written display driver.
- **Cloner setup.** Setup is apt + venv + pip, with no on-device compilation. This protects the target of one setup script in under 30 minutes.

## Consequences

- **Revisit trigger.** Reopen this decision only for a measured bottleneck. Concretely: after heavy imports are deferred or removed, the app still takes more than **5 s** from service start to the first screen (Linux boot excluded), **or** the device runs out of RAM with a Piper voice loaded. Even then, rewrite only the slow component in C++, not the app.
- Startup speed becomes a design concern for the Python code: avoid heavy imports at startup (for example, call the vision API over plain REST rather than through a provider SDK, and import heavy libraries lazily).
