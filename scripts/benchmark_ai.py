"""Exercise actual Piper -> Whisper -> Qwen -> streaming Piper without networking."""
from __future__ import annotations

import argparse
import array
import base64
import io
import json
from pathlib import Path
from time import monotonic
import wave

from mirror.ai_runtime import Stop
from mirror.assistant import Assistant


PROMPTS = (
    ("Give me two ways to organize a tiny desk.", "organize", "desk"),
    ("Why should we keep rivers clean?", "rivers", "clean"),
    ("Give me two uses for a paper clip.", "paper", "clip"),
)


def browser_wav(rendered: bytes, *, prelude_seconds=0, tail_seconds=0) -> bytes:
    """Convert Piper's voice sample to the browser upload PCM contract."""
    with wave.open(io.BytesIO(rendered), "rb") as source:
        rate = source.getframerate()
        if source.getnchannels() != 1 or source.getsampwidth() != 2:
            raise ValueError("Expected mono PCM16")
        samples = array.array("h", source.readframes(source.getnframes()))
    frames = array.array("h", [0]) * int(prelude_seconds * 16000)
    # Average neighbouring samples during downsampling for this synthetic test.
    for i in range(len(samples) * 16000 // rate):
        start, remainder = divmod(i * rate, 16000)
        following = min(start + 1, len(samples) - 1)
        frames.append(round((samples[start] * (16000 - remainder) + samples[following] * remainder) / 16000))
    frames.extend(array.array("h", [0]) * int(tail_seconds * 16000))
    result = io.BytesIO()
    with wave.open(result, "wb") as sink:
        sink.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        sink.writeframes(frames.tobytes())
    return result.getvalue()


def benchmark(assistant, index):
    prompt, *must_hear = PROMPTS[index % len(PROMPTS)]
    clip = browser_wav(assistant.runtime.piper.speak(prompt, Stop()))
    payload = {
        "session": f"bench-{index}", "speak": True,
        "audio": base64.b64encode(clip).decode("ascii"),
    }
    start = monotonic()
    samples = []
    for event in assistant.stream(payload, {}, lambda action: None):
        samples.append((round((monotonic() - start) * 1000), event))
    def grouped(kind):
        return [(ms, event) for ms, event in samples if event["type"] == kind]
    errors = grouped("error")
    if errors:
        raise RuntimeError(errors[0][1]["message"])
    transcript = grouped("transcript")[0][1]["text"]
    if not all(word in transcript.lower() for word in must_hear):
        raise RuntimeError(f"Unexpected real Whisper transcript: {transcript}")
    audio = grouped("audio")
    delta = grouped("delta")
    if not audio or not delta or not grouped("done"):
        raise RuntimeError("The assistant did not finish a spoken model turn")
    for _, item in audio:
        with wave.open(io.BytesIO(base64.b64decode(item["wav"])), "rb") as speech:
            frames = speech.readframes(min(speech.getnframes(), speech.getframerate()))
            if not frames or not any(frames):
                raise RuntimeError("Piper produced no audible sample data")
    metrics = dict(grouped("metrics")[0][1])
    del metrics["type"]
    answer = "".join(event["text"] for _, event in delta).strip()
    return {
        "input": prompt, "transcript": transcript, "answer": answer,
        "measuredAt": "Assistant.stream; after receipt of pre-encoded synthetic WAV",
        **metrics,
        "firstReceivedWavMs": audio[0][0], "lastReceivedDeltaMs": delta[-1][0],
        "audioBeforeLastDelta": next(i for i, (_, event) in enumerate(samples) if event["type"] == "audio")
        < max(i for i, (_, event) in enumerate(samples) if event["type"] == "delta"),
        "wavSegments": len(audio), "doneMs": grouped("done")[0][0],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, choices=range(1, 11), default=3,
                        metavar="1..10", help="How many synthetic spoken turns to measure (default: 3)")
    parser.add_argument("--fixture", type=Path, help="Optional temporary WAV for the fake microphone demo")
    args = parser.parse_args()
    assistant = Assistant()
    assistant.start()
    try:
        if args.fixture:
            rendered = assistant.runtime.piper.speak("Expand the calendar.", Stop())
            args.fixture.write_bytes(browser_wav(rendered, prelude_seconds=0.25, tail_seconds=2.0))
        for index in range(args.runs):
            print(json.dumps(benchmark(assistant, index)), flush=True)
    finally:
        assistant.close()


if __name__ == "__main__":
    main()
