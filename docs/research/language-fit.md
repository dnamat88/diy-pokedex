# Research: C++ or Python for v2 on a Raspberry Pi 3B+?

> **Historical snapshot** from 2026-11-20, research for [#2](https://github.com/dnamat88/diy-pokedex/issues/2). The decision it fed is [ADR 0001](../adr/0001-python-not-cpp.md): Python. Some facts are outdated: the project no longer uses Gemini (recognition now goes through the Free and Paid presets in the [README](../../README.md)), and the display is 320×240, not 240×240. Kept as the evidence behind the decision, not as a guide.

Ticket: #2 (wayfinder research). Facts and trade-offs only; the decision is taken in the language grilling ticket (#6).

Target: Raspberry Pi 3B+ (4x Cortex-A53, 1 GB RAM), Raspberry Pi OS Lite (Trixie, 64-bit), ST7789 240x240 SPI display, Pi camera, one GPIO button, speaker, Piper voice, Gemini vision.

Sources were checked on 2026-11-20. Every claim links to the source that owns it. Where no primary source exists, the text says so and labels the point as **unmeasured**.

## TL;DR

- **Every hardware piece has a first-party or well-maintained path in both languages.** The asymmetry is in *effort*. Python gets high-level libraries (picamera2, an official Gemini SDK, MIT ST7789 drivers, `piper-tts` wheels). C++ gets the lower-level ones (raw libcamera, plain REST, no maintained userspace ST7789 library, a `libpiper` you build from source).
- **There is no official Gemini C++ SDK.** C++ would call the REST API with libcurl plus a JSON library. Python can use the SDK or the same REST call through the stdlib.
- **Licensing hits both languages equally.** Piper's maintained code (`piper1-gpl`) is **GPL-3.0**, and its espeak-ng dependency is GPL-3.0. Linking `libpiper` into a C++ binary or `import piper` in Python raises the same question for an MIT repo. Running the Piper CLI as a separate process is the usual way to keep the boundary clear. *(This note is not legal advice.)*
- **v1's 10 s startup came from importing the Gemini SDK, not from Python itself.** It can be avoided in Python too, with plain REST or a lazy import. C++ has no import cost but adds a compile step: on the Pi, or cross-compiled against a libcamera whose ABI is not stable.
- **The evidence on coding LLMs leans towards Python, but only moderately.** On the one benchmark that reports per-language results, C/C++ had the lowest resolve rate. Python dominates the training-data proxies.

## Comparison table

| Area | Python | C++ |
|---|---|---|
| Camera | `picamera2` (BSD-2), `apt install python3-picamera2`, high-level still capture | `libcamera` C++ API (LGPL-2.1+), no stable ABI; minimal capture example is ~460 lines; or shell out to `rpicam-still` |
| Gemini | Official `google-genai` SDK (Apache-2.0), or REST via stdlib | No official SDK; REST via libcurl + nlohmann/json (both in Debian) |
| Structured output + image | SDK: Pydantic schema + `Part.from_bytes` | Hand-built JSON request (base64 image + JSON schema), parse the response |
| ST7789 | `st7789` (Pimoroni, MIT), `luma.lcd` (MIT), Adafruit RGB Display (MIT) | No maintained MIT userspace library found; write one (~datasheet init + spidev) or use the kernel `panel-mipi-dbi` driver (works from either language) |
| GPIO button | `gpiod` (libgpiod v2, LGPL-2.1+), `python3-libgpiod`; or `gpiozero` (BSD-3) | `libgpiodcxx` (LGPL-2.1+), shipped in Debian `libgpiod-dev` |
| Piper TTS | `pip install piper-tts` (aarch64 wheels, GPL-3.0) or CLI | `libpiper` C API (GPL-3.0), build from source with CMake; or CLI |
| Install for a cloner | apt + venv + pip, no compiler | apt `-dev` packages + compile on the Pi (**time unmeasured**), or cross-compile with a matching sysroot |
| Startup | Interpreter + imports; SDK import cost 10 s in v1 (avoidable) | Native binary, no import cost |
| PC testability | pytest + `unittest.mock`/fakes; hardware libs absent on a PC (need seams) | GoogleTest/GoogleMock; hardware headers absent on a PC (need seams + build flags) |
| LLM evidence | Largest share of training-data proxies; top SWE-bench numbers are on Python | Lowest resolve rate among 9 languages in SWE-bench Multilingual |

## 1. Camera: libcamera (C++) vs picamera2

**Python: picamera2**
- picamera2 is Raspberry Pi's libcamera-based Python library. It is still labelled a **beta** in its README, with "a quite strong presumption against making significant code changes", which in practice means a frozen API. [picamera2 README](https://github.com/raspberrypi/picamera2)
- It comes pre-installed on full images but **not on Lite**. Install it with `sudo apt install python3-picamera2 --no-install-recommends`, a reduced install the README calls suitable for Lite. The README recommends apt over pip, because apt guarantees matching picamera2 and libcamera versions. [picamera2 README](https://github.com/raspberrypi/picamera2)
- It works "on all Raspberry Pi boards right down to the Pi Zero", although "performance in some areas may be worse on less powerful devices". [picamera2 README](https://github.com/raspberrypi/picamera2)
- License: BSD-2-Clause. [GitHub repo metadata](https://github.com/raspberrypi/picamera2)

**C++: libcamera directly**
- libcamera "provides a C++ API that configures the camera, then allows applications to request image frames". [Raspberry Pi camera software docs](https://www.raspberrypi.com/documentation/computers/camera_software.html)
- Raspberry Pi's libcamera fork states: "`libcamera` does not yet have a stable binary interface. Always build `rpicam-apps` after you build `libcamera`." This affects anyone who compiles against libcamera, and especially cross-compilation, because the binary must match the libcamera version on the device. [raspberrypi/libcamera README.rst](https://github.com/raspberrypi/libcamera)
- The library is licensed LGPL-2.1-or-later; the repo also carries GPL texts for tools and kernel headers (see its `LICENSES/` directory). [raspberrypi/libcamera LICENSES](https://github.com/raspberrypi/libcamera/tree/main/LICENSES)
- The reference "minimal" application from a libcamera maintainer, `simple-cam.cpp`, is **461 lines**. It covers the camera manager, configuration, buffer allocation, request queueing and the completion callback. It has no license file and was last pushed in 2023, so treat it as reading material, not code to copy. [kbingham/simple-cam](https://github.com/kbingham/simple-cam)

**Either language: shell out to `rpicam-still`**
- `rpicam-still --output test.jpg` captures a still. The apps are BSD-2 and built on libcamera. An `--immediate` option exists in `core/still_options.hpp` and skips the preview/AE settle delay, at the cost of exposure quality. [Raspberry Pi camera docs](https://www.raspberrypi.com/documentation/computers/camera_software.html), [rpicam-apps source](https://github.com/raspberrypi/rpicam-apps)
- Trade-off: each call launches a new process and re-opens the camera, which costs some latency (**unmeasured on 3B+**). In exchange there is no linking against an unstable ABI.

## 2. Gemini: SDK vs plain REST

- Official Google GenAI SDKs exist for **Python, JavaScript/TypeScript, Go, Java and C#**. **There is no C++ SDK.** The legacy SDKs are "not actively maintained". [Gemini API libraries page](https://aistudio.google.com/docs/libraries)
- `google-genai` (Python) is Apache-2.0, released often (v3.6.1 on 2026-11-18), and pulls in pydantic, an HTTP stack and `google-auth[requests]`. [googleapis/python-genai](https://github.com/googleapis/python-genai), [pyproject.toml](https://github.com/googleapis/python-genai/blob/main/pyproject.toml)
- **Structured output with an image in Python:** pass `response_mime_type='application/json'` and `response_json_schema=Model.model_json_schema()` (Pydantic). Send the image as `types.Part.from_bytes(data=..., mime_type=...)`. [python-genai README](https://github.com/googleapis/python-genai)
- **REST:** the docs now lead with the **Interactions API** (`POST /v1beta/interactions`). The image goes inline as `{"type":"image","data":<base64>,"mime_type":"image/jpeg"}`. Structured output is a `response_format` object with `mime_type: application/json` and a `schema` field. The total inline request is limited to **20 MB**. [Image understanding docs](https://aistudio.google.com/docs/image-understanding), [Structured output docs](https://aistudio.google.com/docs/structured-output)
- **What REST needs in C++:** one HTTPS POST with a JSON body and a JSON response. The candidate libraries are all MIT and all packaged in Trixie: libcurl 8.14 (curl license, MIT-like), nlohmann/json 3.11.3 (MIT), and optionally cpp-httplib (MIT). [sources.debian.org curl](https://sources.debian.org/src/curl/), [nlohmann-json3](https://sources.debian.org/src/nlohmann-json3/), [nlohmann/json](https://github.com/nlohmann/json), [yhirose/cpp-httplib](https://github.com/yhirose/cpp-httplib)
- **What REST needs in Python:** `urllib.request` + `json` from the stdlib. The SDK is not needed for one request type. This choice is independent of the language choice.
- **Risk for both:** the API surface is moving: Interactions API, `Api-Revision` header, model names. An SDK absorbs part of that churn; a hand-written REST client has to follow the docs.

## 3. ST7789 SPI display drivers and licenses

Must be MIT-compatible. Nothing derived from `iraldir/pokedex`, which has no license per GitHub metadata.

**Python (all MIT):**
- `pimoroni/st7789-python` / PyPI `st7789` v1.0.1, MIT, maintained (last push 2026-09). Dependencies: `gpiod`, `gpiodevice`, `numpy`, `spidev`. [repo](https://github.com/pimoroni/st7789-python), [pyproject.toml](https://github.com/pimoroni/st7789-python/blob/main/pyproject.toml), [PyPI](https://pypi.org/project/st7789/)
- `rm-hull/luma.lcd`, MIT, lists ST7789 among supported controllers, depends on `luma.core`. [repo](https://github.com/rm-hull/luma.lcd)
- `adafruit/Adafruit_CircuitPython_RGB_Display`, MIT (uses Blinka on Linux). [repo](https://github.com/adafruit/Adafruit_CircuitPython_RGB_Display)

**C++:**
- A GitHub search for ST7789 Raspberry Pi drivers in C/C++ found **no maintained, licensed userspace library**. The single result has no license.
- `juj/fbcp-ili9341` (MIT, supports ST7789) **declares itself end-of-life**: "The era of fbcp-ili9341 has come to an end". It depends on the deprecated DispmanX API, which current Pi OS (KMS) no longer enables by default. [README](https://github.com/juj/fbcp-ili9341)
- The realistic C++ path is to write a small driver: the controller init sequence from the Sitronix ST7789 datasheet plus Linux `spidev` ioctls and a GPIO line for D/C. The code would be original, so there is no license issue.

**Language-neutral: kernel driver.**
- Raspberry Pi OS ships the `mipi-dbi-spi` overlay (the in-kernel `panel-mipi-dbi` DRM driver). The panel's init commands load from `/lib/firmware/panel.bin`, and the display then shows up as a standard DRM/fbdev device. The older `fbtft` overlay also lists `st7789v`. [firmware overlays README](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README), [notro/panel-mipi-dbi wiki](https://github.com/notro/panel-mipi-dbi/wiki)
- The application then just writes pixels to a framebuffer, in any language. The kernel driver is GPL-2.0, but it is part of the OS, not linked into the app. Trade-off: the setup script has to install an overlay line and a firmware blob generated from the init sequence. Rotation and offsets are set by overlay parameters (`x-offset`, `y-offset`, …).

## 4. GPIO button: libgpiod

- libgpiod v2 ships the core C library plus **C++, Python, Rust and GLib bindings in the same repo**. Core and bindings are LGPL-2.1-or-later; the tools are GPL-2.0. [brgl/libgpiod](https://github.com/brgl/libgpiod), [LICENSES/](https://github.com/brgl/libgpiod/tree/master/LICENSES)
- Debian Trixie packages **libgpiod 2.2.1** as `libgpiod3`, `libgpiod-dev` (C **and** C++ `libgpiodcxx`, built with `--enable-bindings-cxx`), `python3-libgpiod` and `gpiod` (tools). [Debian source: libgpiod](https://sources.debian.org/src/libgpiod/2.2.1-2+deb13u1/debian/)
- PyPI `gpiod` is at 2.6.0 (LGPL-2.1-or-later, Python ≥ 3.10), newer than Debian's. [PyPI gpiod](https://pypi.org/project/gpiod/)
- Python alternative: `gpiozero` (BSD-3), a higher-level button API with hold detection built in (`Button.when_held`, `hold_time`). It is relevant to "hold to cycle language" and "long hold to shut down". [gpiozero](https://github.com/gpiozero/gpiozero)
- Licensing: LGPL with dynamic linking (C++) or import (Python) is generally compatible with an MIT application, as long as the LGPL library itself stays replaceable. That holds by default with distro shared libraries.

## 5. Piper TTS

- The original `rhasspy/piper` (MIT) is **archived**; its README now says "Development has moved: https://github.com/OHF-Voice/piper1-gpl". Its last binary release (2023.11.14-2) included `piper_linux_aarch64.tar.gz`. [rhasspy/piper](https://github.com/rhasspy/piper)
- `OHF-Voice/piper1-gpl` is the maintained version: **GPL-3.0**, v1.8.0 (2026-09-04), and the Open Home Foundation is "looking for maintainers". It embeds **espeak-ng** (GPL-3.0) for phonemization. [piper1-gpl README](https://github.com/OHF-Voice/piper1-gpl), [espeak-ng](https://github.com/espeak-ng/espeak-ng)
- **Python:** `pip install piper-tts`; the release publishes `manylinux aarch64` abi3 wheels. API: `PiperVoice.load(...)` then `synthesize_wav` / streaming `synthesize`. Runtime is onnxruntime, which has `cp313 manylinux_2_28_aarch64` wheels; Trixie ships Python 3.13. [API_PYTHON.md](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/API_PYTHON.md), [releases](https://github.com/OHF-Voice/piper1-gpl/releases), [PyPI onnxruntime](https://pypi.org/project/onnxruntime/)
- **C++:** `libpiper` is a shared library with a C-style API (`piper_create`, `piper_synthesize_start/next`, `piper_free`). It is built with CMake, which downloads/builds espeak-ng and fetches prebuilt onnxruntime from NuGet. **There are no prebuilt libpiper binaries in the releases**, only Python wheels. [libpiper README](https://github.com/OHF-Voice/piper1-gpl/tree/main/libpiper)
- **CLI (either language):** the docs say the CLI "can be slow … because it needs to load the voice model each time" and recommend the HTTP server for repeated use. [CLI.md](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md)
- **License consequence (both languages):** linking `libpiper` (C++) or importing `piper` in-process (Python) combines GPL-3.0 code with the MIT application. Calling a separate process (CLI or HTTP server) keeps the two programs apart. The other option is the archived MIT `rhasspy/piper` binary, which still bundles GPL espeak-ng. Voice models carry **their own** licenses per dataset; see [LICENSING.md](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md) and [COMMERCIAL_USE.md](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md). *Not legal advice; flag for the maintainer.*
- **Speed on a Pi 3B+: unmeasured.** No primary source benchmarks Piper on Cortex-A53. The same onnxruntime does the work in every route, so the language matters little for synthesis time; what matters is model load time (once per process).

## 6. Build and install for a cloner

**Python**
- Trixie's system Python is **3.13.5**. [Debian python3-defaults](https://sources.debian.org/src/python3-defaults/)
- Debian marks the system Python as externally managed ([PEP 668](https://peps.python.org/pep-0668/)), so pip packages go into a venv. Apt-only packages like `python3-picamera2` require `python3 -m venv --system-site-packages`, which is the pattern the picamera2 README's apt recommendation implies.
- No compiler is needed when aarch64 wheels exist. They exist for `piper-tts` and `onnxruntime`; `numpy` and `spidev` also come from apt or wheels.
- Modify and rebuild: edit the `.py` file and restart the service.

**C++**
- Trixie ships GCC 14 (`gcc-defaults` 1.220), plus `libgpiod-dev`, `libcamera-dev`, `libcurl4-openssl-dev`, `nlohmann-json3-dev` and `googletest`. [Debian gcc-defaults](https://sources.debian.org/src/gcc-defaults/), [googletest](https://sources.debian.org/src/googletest/)
- `libpiper` is not packaged, so the setup script must build it with CMake, or the project uses the CLI instead.
- **On-device compile time on a 3B+ is unmeasured.** Known risk factors: 1 GB RAM shared with the GPU split, and header-heavy libraries (nlohmann/json) that raise per-file compiler memory. Builds would likely need `-j1` or `-j2` plus swap. Measure this in a prototype before promising the "under 30 minutes" target.
- **Cross-compiling** works with Debian's `crossbuild-essential-arm64` plus a sysroot. Because libcamera "does not yet have a stable binary interface", the sysroot must match the libcamera version on the device exactly. [raspberrypi/libcamera README](https://github.com/raspberrypi/libcamera), [Debian CrossToolchains wiki](https://wiki.debian.org/CrossToolchains)
- Alternatively, CI could publish prebuilt aarch64 binaries. A cloner then downloads instead of compiling, but the binaries still break when the Pi's libcamera is upgraded.
- Modify and rebuild for a newcomer: edit, run `cmake --build`, restart. On the Pi this is slow; the PC loop needs cross-compiling or running against fakes.

## 7. Boot-to-ready time, CPU and RAM

- **The v1 measurement:** `import google.genai` took ~10 s on this Pi. That is the SDK's import tree (pydantic, an HTTP stack, google-auth), not the interpreter.
- **Python mitigations exist:**
  - plain REST through the stdlib (section 2);
  - deferring the import until the first scan;
  - [PEP 810](https://peps.python.org/pep-0810/) explicit `lazy import`, which is **Final** but only in **Python 3.15**, not Trixie's 3.13;
  - `python -X importtime` to find the slow imports. [Python docs: -X importtime](https://docs.python.org/3/using/cmdline.html#cmdoption-X)
- **C++** has no import phase; startup is dynamic linking plus whatever the app initializes. Loading the Piper voice model and opening the camera cost the same in both languages, because both run native code underneath.
- **RAM:** no primary benchmark exists for this stack on a 3B+ (**unmeasured**). Expect a few tens of MB more for a Python process with numpy/Pillow/SDK loaded than for the equivalent C++ binary. The dominant consumers, the onnxruntime voice model and the camera buffers, are the same in both languages.
- **Suggested measurement for the prototype:** `systemd-analyze` from boot to the service reaching ready, plus `/proc/<pid>/status` VmRSS after one scan, for both a minimal Python and a minimal C++ skeleton.

## 8. Testability on a PC

- **Python:** pytest plus `unittest.mock` or hand-written fakes. Hardware libraries (picamera2, gpiod, spidev) do not install on a dev PC, so they must sit behind a seam and be imported only in the real adapter. Duck typing makes fakes cheap.
- **C++:** GoogleTest/GoogleMock (BSD-3, packaged in Trixie) or Catch2. Fakes require an interface (abstract class or template seam), and the real adapters must be excluded from the PC build by a CMake option, since libcamera/libgpiod headers may be missing there. More boilerplate, but the compiler checks the seams.
- **GPIO in both languages:** libgpiod ships a kernel-level simulator, the `gpio-sim` module plus `libgpiosim`, which its own C++, Python and Rust test suites use. It needs root and the module, so it suits CI on Linux, not a unit test. [libgpiod docs/testing.rst](https://github.com/brgl/libgpiod/blob/master/docs/testing.rst)
- **Display in both languages:** render the card to an in-memory RGB buffer and compare or save it as PNG on the PC. This is the same in both languages, and simpler if the kernel framebuffer route is used, because the app then only produces a buffer.

## 9. How well coding LLMs handle each language (evidence)

- **SWE-bench Multilingual** has 300 tasks across C, C++, Go, Java, JS/TS, PHP, Ruby and Rust (Python is excluded because it is the original SWE-bench). With Claude 3.7 Sonnet + SWE-agent, **C/C++ had the lowest resolve rate (12/42, ~29%)** and Rust the highest (~58%). The same setup scored 63% on the Python-based SWE-bench Verified. Caveats: different task sets, an early-2025 model, and only 12 C++ tasks. [swebench.com/multilingual](https://www.swebench.com/multilingual.html)
- **MultiPL-E** (Cassano et al.) translated HumanEval/MBPP into 18 languages. Its abstract reports that Codex "matches or even exceeds its performance on Python for several other languages", and the paper relates performance to language frequency. On small, self-contained functions the gap between popular languages is therefore small. [arXiv:2208.08227](https://arxiv.org/abs/2208.08227)
- **The Aider polyglot benchmark** includes C++ (26 exercises) and Python (34), but publishes **no per-language scores**, so it gives no evidence either way. [aider.chat polyglot](https://aider.chat/2024/12/21/polyglot.html)
- **Training-data proxies:**
  - GitHub Octoverse 2024 ranked Python #1 and C++ #6 by usage. [Octoverse 2024](https://github.blog/news-insights/octoverse/octoverse-2024/)
  - Octoverse 2025 put TypeScript #1 by monthly contributors (Aug 2025) and noted that typed languages help AI-assisted coding; Python still leads new AI projects. [Octoverse 2025](https://github.blog/news-insights/octoverse/octoverse-a-new-developer-joins-github-every-second-as-ai-leads-typescript-to-1/)
- **Reading the evidence:** for repo-level work (multi-file changes, build systems, memory/lifetime bugs), the only per-language data puts C/C++ last. For self-contained functions the gap is small. A compiler and static types do catch some AI mistakes before runtime in C++, but Python can get part of that from type hints plus mypy/pyright.
- **No primary source found** comparing review quality (rather than generation quality) per language.

## Open points for the grilling

1. Is Piper's GPL-3.0 acceptable in-process, or must v2 call it as a separate process? This applies to both languages.
2. Should v2 drive the display through the kernel driver (`mipi-dbi-spi`) or through a userspace driver? The kernel route removes the "no C++ ST7789 library" gap and makes the display language-neutral.
3. Should v2 use the Gemini SDK or plain REST? This alone decides most of the v1 startup problem.
4. Is on-device C++ compile time compatible with "setup in under 30 minutes"? It needs a measurement.
5. How much does the maintainer value reading and reviewing the code? The human only reviews, and C++ review is harder for a beginner.
