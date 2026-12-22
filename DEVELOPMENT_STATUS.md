# Smart Mirror P0 — development status

**Last verified:** 2026-12-22. **State:** P0 implementation present; final independent review and real-host acceptance are open. The workspace has no Git commits yet. Scope remains the software-only grant prototype.

## Milestones and evidence

| Milestone | State | Evidence |
| --- | --- | --- |
| Research and reuse | Done | Inspected Luma at `873feb7c0fb7e0f30ec24efaa29f436a4576ffae`, its local services and earlier throughput benchmark, and MagicMirror², Reflect, and Glance. Reused the installed llama.cpp, whisper.cpp, Piper and compatible weights under `~/ryze-tools` and `~/ryze-models`; no third-party code, binaries or model weights are bundled. See [attribution and license boundaries](docs/ATTRIBUTION.md). Do not repeat this research unless a dependency, model, or licensing assumption changes. |
| Adaptive dashboard and settings | Implemented; logic verified | `web/src/` provides a black, edge-anchored dashboard with Far/Medium/Near, Ambient/Morning/Productivity/Assistant, contextual rules and independent widget overrides. Shared settings control distance, mode, accent, widget visibility, location and local lists. UI behavior tests pass; physical browser layout and screenshots remain open. |
| Persistence and live weather | Implemented; offline checks pass | `mirror/state.py` owns SQLite settings, tasks, priorities, deadlines and events with labeled demo data. `mirror/weather.py` normalizes Open-Meteo and returns fresh, stale, or unavailable data; no simulated weather is labeled live. HTTP/state tests run in memory; actual weather fetch is unverified from the blocked workspace network. |
| Local assistant | Implemented; real model path exercised | `mirror/assistant.py` routes allowlisted, reversible dashboard controls independently of generated text. The local Whisper → Qwen → Piper pipeline supports retained conversation context and briefings, streamed tokens/clauses, and exact-turn cancellation. In-memory HTTP with synthetic speech persisted “Expand the calendar” and returned a real Piper WAV. A real Qwen follow-up recalled “Birch” within its session. |
| Latency baseline | Measured, not device acceptance | Intel Core Ultra 7 165U, cold llama-completion CLI, resident Piper, 3 synthetic voice turns. First Qwen token **2.44–3.40 s** from model dispatch; first WAV **4.15–6.56 s** from pre-encoded upload (median **4.60 s**). First audio preceded the last text delta in all 3 turns. See [benchmarks and clocks](docs/LATENCY.md). No speaker timing or warmed-server comparison yet; the **1–2 s** target is unproven. |
| Final review and release evidence | Open | Initial review identified cancellation ordering/stale mutation risks, microphone graph cleanup, and runtime readiness/diagnostics gaps. Targeted fixes and regressions landed for exact turn IDs and early cancel, old-turn action suppression, microphone cleanup and false-ready/failure handling. Local test counts below; independent re-review/checkpoint and browser/device evidence are still required. |

## Architecture decisions

- **Dependency-free build:** strict TypeScript compiled with `tsc`, static CSS/HTML, and Python standard-library HTTP/SSE. React/Vite and FastAPI were preferred, but were neither installed nor retrievable in the network-disabled workspace. Do not introduce a second stack for P0.
- **One local server:** `./run` builds the frontend and binds to loopback; `/` and `/settings` share SQLite state. Same-origin request validation, bounded audio/JSON and explicit action validation keep generated text out of the mutation path. No authentication or public binding.
- **Local audio/inference:** browser Web Audio supplies the real capture/output waveform and endpointing; mono PCM WAV feeds Whisper. A warmed llama-server with prompt caching is preferred on the host; CLI is a fallback. Piper is resident and synthesizes clauses while generation continues. Weather coordinates are the only external request data; assistant text/audio remains local.
- **Durable tracking:** OMX `G001-smart-mirror-grant-prototype-p0` is `in_progress`. See `.omx/ultragoal/goals.json` and `.omx/ultragoal/ledger.jsonl` for the accepted stack/sandbox decision. The active Codex aggregate goal is verified via its goal tool; a CLI warning without a fresh snapshot is not proof that it disappeared. Do not manually edit either file or mark completion from CLI state alone.

## Latest reproducible checks

| Check | Latest result |
| --- | --- |
| `python3 -m unittest discover -s tests -q` | **30 passed**, including exact-turn HTTP/AI cancellation and persistence. |
| `tsc -p web/tsconfig.json` then `node web/test.mjs` | Build passed; **7 passed**. This workspace compiler is `~/projects/environment-tests/web/node_modules/.bin/tsc` if `tsc` is not on PATH. |
| `MIRROR_LLM_MODE=cli python3 -m scripts.benchmark_ai --runs 3` | Earlier measured **3/3** real Whisper/Qwen/Piper streams; timing above. |
| `./run` | Compiled web assets, then `Cannot start the Smart Mirror loopback server: [Errno 1] Operation not permitted` in this sandbox. Chromium could not launch here; no screenshots were captured. |
| Git history and staging | `git log -1` reports unborn `master`. Scoped `git add` failed: `fatal: Unable to create '/home/dhina/Projects/Smart_Mirror/.git/index.lock': Read-only file system`. No changes staged or committed; the source files remain in the workspace. |

## Resume in priority order

1. **P0 — Finish local verification and independent review.** Start with this file and `omx ultragoal status`; obtain a fresh Codex goal snapshot for the existing aggregate objective. Rerun the Python tests, TypeScript build, Node tests, and a real CLI model check after any final repairs. Obtain independent Code Reviewer and Architect verdicts on the current tree; record evidence/blockers in the existing story. Do not recreate the workflow, repeat baseline research, or close it while evidence is missing.
2. **P0 — Verify on a normal local host with loopback, Chromium, network and audio available.** Follow [README launch and smoke instructions](README.md), using a separate demo SQLite database for smoke. Run `node web/smoke.mjs` and inspect the PNGs for all edge positions, density changes, modes and settings. Confirm a real Open-Meteo response, local task/calendar persistence, assistant-driven expansion and undo, and return to the previous display mode. Keep generated screenshots only from actual browser runs.
3. **P0 — Prove physical voice and record measured clocks.** Use the real microphone and speaker to verify both waveform paths, cancellation, and streamed playback. Measure actual end-of-speech to first audible output plus first visible token. Benchmark warmed llama-server with `MIRROR_LLM_MODE=server python3 -m scripts.benchmark_ai --runs 3`; distinguish end-to-audio measurements from first-WAV estimates in `docs/LATENCY.md`.
4. **Milestone history.** After verifying the retained baseline in a normal writable checkout of this repository, make one scoped local baseline commit. Commit subsequent verified milestones with focused messages; do not fabricate previous commits, change remotes, or stage runtime locks, databases, binaries or model files. Report actual commit IDs or the exact blocker.
5. **Update before pausing.** Record the verified test counts, independent review verdicts, failed/passed host checks, artifact paths, commit IDs, and the single next actionable task here. Finish the OMX final gate only with the supported fresh goal snapshot and quality evidence, then stop at P0.
