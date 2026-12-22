# Kairo — Smart Mirror (still. software prototype)

A local grant prototype: an adaptive 16:9 dashboard with an open reflective center, persistent calendar and tasks, live weather when online, and a local Whisper → Qwen → Piper assistant.

## Product vision

Kairo is planned as a wall-mounted smart mirror for everyday organization without a subscription AI service. Its reflective center remains usable as a mirror while an adaptive dashboard presents calendar, tasks, weather and context.

The intended final system combines local voice interaction and proactive organizational assistance with a mini PC, display, microphone and speaker. Presence and light sensing, environmental measurements, physical buttons and rotary controls are planned. Optional RGB ambient backlighting is also planned.

The architecture is intended to be modular so users can replace models, add services and personalize the experience. The first physical prototype is a future milestone, not a completed product.

## Status and roadmap

This repository contains a software P0, preliminary CAD exports and local AI benchmark material. Physical assembly, sensor and control integration, enclosure fit and end-to-end device validation remain to be completed. See DEVELOPMENT_STATUS.md for detailed status.

Next: assemble and test the mirror, integrate sensors and controls, refine voice and the dashboard, and evaluate reminder reliability, scheduling accuracy, power use and latency. Under three seconds for an initial routine voice response and under seven seconds for most organizational requests are goals, not measured guarantees.

## Repository guide

CAD/ holds four preliminary mechanical exports. benchmarks/ contains AI benchmark material; evaluation/ and docs/LATENCY.md provide evaluation context. mirror/, web/, scripts/ and tests/ contain software and supporting material. docs/ contains attribution and hardware notes.

## Launch

Requires Bash, Python 3.11+, Node.js 22+, and TypeScript available as `tsc` or via `TSC=/path/to/tsc`. The launcher builds the browser assets without installing packages.

```sh
./run
```

Open **http://127.0.0.1:8765** on the machine running the server. **Settings** (or **/settings**) edits the same local settings. `PORT` changes the port. `MIRROR_DATA` changes the SQLite path from `.mirror-data/mirror.sqlite3`. On a new database, `./run --no-demo` starts without the labeled sample calendar and tasks. No starter data or models are downloaded by the launcher.

The assistant discovers the existing tools under `~/ryze-tools` and weights under `~/ryze-models`: Qwen3.5-2B Q4_K_M, Whisper base and the Piper Lessac medium voice. Use `MIRROR_TOOLS` and `MIRROR_MODELS` to change those roots. For individual overrides:

| Runtime | Executable and model variables |
| --- | --- |
| llama.cpp | `MIRROR_LLAMA_SERVER`, `MIRROR_LLAMA_COMPLETION`, `MIRROR_LLM_MODEL` |
| whisper.cpp | `MIRROR_WHISPER_BIN`, `MIRROR_WHISPER_MODEL` |
| Piper | `MIRROR_PIPER_BIN`, `MIRROR_PIPER_MODEL` (keep its adjacent `.onnx.json`) |

`MIRROR_LLM_MODE=auto` prefers the warmed local server and falls back to the CLI; set it to `server` or `cli` to require that path. `MIRROR_LLAMA_PORT` defaults to 8091; `MIRROR_AI_THREADS` defaults to up to 8. The dashboard still works when AI is unavailable.

## Two-minute demo

1. Select **Morning**. Press **3 → 2 → 1** (or use the slider) to move from Far through Medium to Near. Notice how the edges disclose more detail without filling the center. Try **Productivity** at the same distance.
2. Press **V** or click the microphone, grant browser permission, and say **“Expand the calendar.”** Watch the waveform during capture and playback. The assistant temporarily takes over, then returns to the prior display. The keyboard icon opens typed input; **Esc** cancels.
3. Ask **“What should I focus on today?”** and follow up with **“Why?”** to demonstrate generated speech and conversation memory. In Morning, **Generate briefing** requests a separate daily summary. Try **“Undo”** after an assistant layout change.
4. Go to **Settings** to change accent, distance, mode and a widget setting. Add an event or a priority task; return to the mirror to verify the change. Calendar and task samples are labeled **Demo data**. Live weather requires network access; set your city label and coordinates in Settings.

## Verification and limits

```sh
python3 -m unittest discover -s tests -v
tsc -p web/tsconfig.json
node web/test.mjs
MIRROR_LLM_MODE=cli python3 -m scripts.benchmark_ai --runs 3
```

**Measured on 3 synthetic voice turns:** first visible Qwen token in **2.44–3.40 s** from model dispatch; first valid response WAV in **4.15–6.56 s** from pre-encoded audio submission (median **4.60 s**). Piper produced the first audio segment before the last Qwen delta on all three turns. This was the cold llama-completion CLI path, not the warmed resident server. See [latency results and method](docs/LATENCY.md). A separate in-memory HTTP check ran real Whisper on “Expand the calendar,” persisted the widget change and returned Piper WAV; a real Qwen follow-up recalled “Birch” from the same conversation. These checks did not use a physical microphone or measure end-of-speech to audible playback.

**Browser smoke and screenshots:** On a machine with Playwright and its Chromium available, start a separate local instance because the smoke changes settings and undo state:

```sh
# Terminal 1
PORT=8766 MIRROR_DATA="$(mktemp -d)/smoke.sqlite3" ./run
# Terminal 2
MIRROR_URL=http://127.0.0.1:8766 node web/smoke.mjs
```

The smoke checks all 12 distance/mode combinations and captures PNGs in `screenshots/`. To also exercise the browser voice path with synthetic microphone input, create a fixture with `MIRROR_LLM_MODE=cli python3 -m scripts.benchmark_ai --runs 1 --fixture /tmp/still-mirror-voice.wav` and set `MIRROR_VOICE_WAV=/tmp/still-mirror-voice.wav` on the smoke command. This does not replace a physical voice/audio test.

The implementation uses dependency-free TypeScript and the Python standard library with server-sent events instead of React/Vite and FastAPI because those packages were not installed and the build environment had no network access. The sandbox denied loopback sockets and could not start Chromium, so this run did not produce dashboard screenshots or verify the dashboard in a browser, live weather, physical audio, or warmed llama-server latency. An unavailable forecast is never presented as live data. This is not a multi-user server or a hardware integration.

See [Research and attribution](docs/ATTRIBUTION.md) for project and dataset credits.
