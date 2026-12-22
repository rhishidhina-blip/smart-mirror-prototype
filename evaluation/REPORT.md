# Smart mirror LLM benchmark

Generated: 2026-12-19T18:32:45

## Recommendation

**No configuration passed all deployment gates.** Use the ranking and failed cases to decide whether to improve the schema/prompt, test another model, or choose faster hardware. Do not deploy the top row blindly.

## Ranking

| Model | Quant | Routing % | Brief % | Native % | Critical errors | tok/s | Median route s | P90 route s | First text s | Peak RSS MiB | Score | Gate |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Qwen3.5-2B | Q4_K_M | 78.12 | 100.0 | 100.0 | 7 | 18.516 | 2.138 | 3.958 | 0.605 | 2290.1 | 86.13 | FAIL |
| Qwen3.5-2B | Q5_K_M | 75.0 | 100.0 | 100.0 | 6 | 21.187 | 1.621 | 2.212 | 0.583 | 1970.1 | 85.0 | FAIL |
| Qwen3.5-2B | Q6_K | 75.0 | 100.0 | 100.0 | 7 | 19.798 | 1.457 | 2.355 | 0.589 | 2079.7 | 84.9 | FAIL |
| Gemma-4-E2B | Q5_K_M | 75.0 | 100.0 | 100.0 | 8 | 16.636 | 1.824 | 2.842 | 0.281 | 3489.3 | 83.32 | FAIL |
| Gemma-4-E2B | Q6_K | 75.0 | 100.0 | 100.0 | 8 | 14.59 | 2.127 | 3.469 | 0.291 | 4586.2 | 82.3 | FAIL |
| Gemma-4-E2B | Q4_K_M | 75.0 | 100.0 | 100.0 | 8 | 13.471 | 2.572 | 3.373 | 0.275 | 4328.5 | 81.74 | FAIL |
| Qwen3-1.7B | Q4_K_M | 68.75 | 100.0 | 100.0 | 10 | 18.992 | 1.627 | 2.982 | 0.747 | 2346.3 | 80.75 | FAIL |
| Qwen3.5-2B | Q8_0 | 75.0 | 75.0 | 100.0 | 8 | 17.021 | 1.645 | 2.779 | 0.686 | 2492.6 | 79.76 | FAIL |
| Qwen3-1.7B | Q8_0 | 68.75 | 100.0 | 100.0 | 10 | 16.997 | 1.582 | 2.52 | 0.911 | 2396.9 | 79.75 | FAIL |
| Qwen3.5-9B | Q5_K_M | 90.62 | 100.0 | 100.0 | 3 | 5.495 | 5.523 | 8.941 | 2.84 | 7553.0 | 79.7 | FAIL |
| Qwen3.5-9B | Q4_K_M | 90.62 | 100.0 | 100.0 | 3 | 5.961 | 5.33 | 8.017 | 2.532 | 9320.9 | 78.83 | FAIL |
| Qwen3-1.7B | Q6_K | 68.75 | 75.0 | 100.0 | 10 | 19.581 | 1.393 | 2.327 | 0.589 | 2004.9 | 77.29 | FAIL |
| Gemma-4-E2B | Q3_K_M | 62.5 | 100.0 | 100.0 | 9 | 18.749 | 1.652 | 2.417 | 0.281 | 3060.1 | 76.87 | FAIL |
| Qwen3.5-9B | Q3_K_M | 81.25 | 100.0 | 100.0 | 6 | 6.166 | 5.53 | 8.474 | 2.699 | 7287.3 | 74.85 | FAIL |
| Qwen3-1.7B | Q5_K_M | 62.5 | 75.0 | 100.0 | 12 | 21.75 | 1.345 | 2.117 | 0.528 | 1850.8 | 73.75 | FAIL |
| Qwen3.5-9B | Q6_K | 87.5 | 100.0 | 100.0 | 4 | 3.769 | 8.654 | 13.315 | 3.72 | 8392.8 | 73.34 | FAIL |
| Qwen3-4B | Q4_K_M | 78.12 | 50.0 | 100.0 | 7 | 8.515 | 3.586 | 6.65 | 1.342 | 4859.4 | 72.0 | FAIL |
| Phi-4-mini | Q4_K_M | 65.62 | 75.0 | 0.0 | 9 | 10.315 | 3.028 | 4.622 | 0.996 | 4339.2 | 70.69 | FAIL |
| Ministral-3-3B | Q4_K_M | 75.0 | 25.0 | 100.0 | 7 | 13.278 | 2.386 | 3.821 | 0.757 | 4061.3 | 70.39 | FAIL |
| Gemma-4-E4B | Q4_K_M | 71.88 | 100.0 | 100.0 | 9 | 7.332 | 7.621 | 19.698 | 0.9 | 7370.5 | 69.53 | FAIL |
| Llama-3.1-8B | Q4_K_M | 71.88 | 75.0 | 100.0 | 9 | 6.607 | 3.617 | 6.226 | 1.881 | 8711.7 | 68.47 | FAIL |
| Ministral-3-8B | Q4_K_M | 78.12 | 75.0 | 100.0 | 7 | 6.096 | 6.583 | 10.64 | 1.855 | 9143.9 | 67.8 | FAIL |
| Qwen3.5-0.8B | Q8_0 | 40.62 | 100.0 | 100.0 | 13 | 35.864 | 0.679 | 1.26 | 0.318 | 1332.2 | 64.37 | FAIL |
| Gemma-3-4B | Q4_K_M | 75.0 | 50.0 | 0.0 | 7 | 8.841 | 12.792 | 16.13 | 2.064 | 4475.3 | 64.11 | FAIL |
| Llama-3.2-3B | Q4_K_M | 50.0 | 75.0 | 100.0 | 12 | 14.121 | 1.805 | 2.811 | 0.76 | 3921.8 | 63.31 | FAIL |
| SmolLM3-3B | Q4_K_M | 46.88 | 75.0 | 0.0 | 12 | 11.913 | 2.196 | 3.4 | 1.055 | 3602.2 | 60.33 | FAIL |
| Qwen3.5-0.8B | Q4_K_M | 43.75 | 50.0 | 100.0 | 13 | 37.805 | 0.784 | 1.59 | 0.309 | 1257.0 | 58.75 | FAIL |
| Qwen3.5-4B | Q4_K_M | 40.62 | 100.0 | 100.0 | 10 | 8.722 | 3.59 | 5.651 | 1.41 | 5164.6 | 57.09 | FAIL |
| Qwen3.5-0.8B | Q5_K_M | 34.38 | 75.0 | 100.0 | 13 | 42.455 | 0.618 | 1.294 | 0.291 | 1125.9 | 56.88 | FAIL |
| Qwen3.5-0.8B | Q6_K | 40.62 | 50.0 | 100.0 | 13 | 40.816 | 0.637 | 1.14 | 0.285 | 1172.6 | 56.87 | FAIL |
| Gemma-3-1B | Q4_K_M | 3.12 | 75.0 | 0.0 | 21 | 29.393 | 3.54 | 5.309 | 0.504 | 1063.5 | 36.6 | FAIL |

## Method and limits

- 32 deterministic routing tasks, 4 grounded spoken-answer checks, and 4 native tool-call probes. All tools are mocked; no calendar, reminders, or hardware are changed.
- Main interface: validated JSON action protocol with exact argument checking. Native tool-calling is separately reported, not required for this architecture. Briefs use keyword rubrics, not a full semantic evaluation; review the saved outputs for top candidates.
- Score: 60% routing, 15% briefing, 10% decode speed (20 tok/s target), 10% median route latency (3 s target), 5% median first spoken-text token latency (2 s target), with a memory penalty above 6 GiB. Missing telemetry receives no speed credit.
- Deployment gate: routing ≥90%, zero failures on critical routing cases, briefing ≥75%, measured decode ≥10 tok/s, server RSS ≤6 GiB and route median ≤8 s. These are screening targets, not production guarantees.
- Prompt cache, single slot, CPU-only, no extended thinking requested; model templates may ignore that setting. First text token is not first audio. Briefs measure time to first visible text (not hidden reasoning).
- Peak RSS is sampled for the llama-server process, not the whole system; reserve about 5–7 GiB of a 16 GiB mini PC for Linux, dashboard, Whisper, Piper, wake word, backend and headroom. These supporting models are not benchmarked concurrently here.
- The WSL laptop (and its CPU scheduling and bandwidth) is not a mini PC simulator. Re-run the finalists on actual target hardware including the complete voice pipeline before purchase/production validation if possible.
- The dataset is a small synthetic screening suite; the winning model still needs independent paraphrases and end-to-end checks. Failed downloads and unsupported templates are recorded, not silently omitted.

## Unavailable or failed configurations


## Files

- ranking.csv: sortable summary.
- all_results.json: full prompts, responses, scores, timing, metadata.
- runs/: each configuration’s raw results and server logs; finalist llama-bench logs if enabled.
