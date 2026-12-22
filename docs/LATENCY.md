# P0 local assistant latency

Measured December 22, 2026 on an Intel Core Ultra 7 165U (x86-64) with the installed Qwen3.5-2B Q4_K_M weights, whisper.cpp multilingual base and Piper Lessac medium. The benchmark requested 8 CPU threads for llama.cpp and 4 for Whisper. Piper stayed resident. Each Whisper and llama-completion call started a new process. The workspace sandbox blocks opening loopback sockets, so the resident llama-server path was not timed.

Reproduce with the installed model paths (see [README](../README.md) for overrides):

```sh
MIRROR_LLM_MODE=cli python3 -m scripts.benchmark_ai --runs 3
```

The benchmark used Piper to create spoken inputs in advance, converted them to the browser's mono 16 kHz PCM16 WAV format, and passed them through the same assistant stream used by the HTTP handler. Whisper produced each transcript. Qwen generated a novel response, and Piper output validated, non-silent WAV segments.

| Prompt spoken to Whisper | Whisper | Qwen first visible token¹ | First valid response WAV² | Last Qwen delta² | WAV segments |
| --- | ---: | ---: | ---: | ---: | ---: |
| Give me two ways to organize a tiny desk. | 561 ms | 2,437 ms | 4,147 ms | 5,514 ms | 2 |
| Why should we keep rivers clean? | 528 ms | 2,457 ms | 4,602 ms | 5,626 ms | 2 |
| Give me two uses for a paper clip. | 547 ms | 3,402 ms | 6,561 ms | 9,700 ms | 3 |

¹ From Qwen dispatch, including cold CLI process and model load but excluding speech recognition.  
² From submission of the pre-encoded WAV to the assistant service. The median first-WAV time was 4,602 ms.

**Streaming evidence:** the first audio event preceded the final text delta in all 3 turns. Whisper recognized the three questions, normalizing “paper clip” to “paperclip.” An earlier trial misrecognized “tide pools” as “tight pools”; this is a latency sample, not an ASR accuracy evaluation.

**Not measured:** physical microphone endpoint latency, output buffering, first audible playback at a speaker, or the resident llama-server/KV-cache speed-up. A real spoken turn adds microphone endpoint wait, upload, browser decoding and device output time. The cold-CLI path did not reach the 1–2 second target. Where loopback is available, the default launcher starts and warms a resident llama-server and reuses compatible prompt prefixes; rerun the benchmark with `MIRROR_LLM_MODE=server` to measure that configuration on the demo machine.
