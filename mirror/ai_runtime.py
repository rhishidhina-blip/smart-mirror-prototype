"""Local model processes. Only the resident llama.cpp runtime uses a socket."""
from __future__ import annotations

import base64
import binascii
import codecs
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import http.client
import io
import json
import logging
import os
from pathlib import Path
import re
import select
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
from time import monotonic
from typing import Iterator
import wave


log = logging.getLogger(__name__)
MAX_VOICE_FRAMES = 30 * 16_000
MAX_WAV = MAX_VOICE_FRAMES * 2 + 100
MAX_SYNTH_WAV = 1024 * 1024
QWEN_END_MARKER = "[end of text]"
LLAMA_STARTUP_TIMEOUT = 25


class RuntimeErrorMessage(Exception):
    """Expected local-runtime failure safe to report through the UI."""


class Interrupted(Exception):
    """User cancellation or stream disconnection."""


class Stop:
    """Cancellation signal, with callbacks for operations blocked on I/O."""

    def __init__(self):
        self._flag = threading.Event()
        self._lock = threading.Lock()
        self._callbacks = set()

    def check(self):
        if self._flag.is_set():
            raise Interrupted

    def wait(self, seconds):
        self._flag.wait(seconds)
        self.check()

    def cancel(self):
        with self._lock:
            self._flag.set()
            callbacks = tuple(self._callbacks)
        for callback in callbacks:
            callback()

    @contextmanager
    def interrupt_with(self, callback):
        with self._lock:
            self.check()
            self._callbacks.add(callback)
        try:
            yield
        finally:
            with self._lock:
                self._callbacks.discard(callback)

    @contextmanager
    def hold(self, lock):
        while not lock.acquire(timeout=0.05):
            self.check()
        try:
            self.check()
            yield
        finally:
            lock.release()


def _envpath(name, default, command=None):
    if value := os.environ.get(name):
        return Path(value).expanduser()
    if default.is_file() or not command:
        return default
    return Path(shutil.which(command) or default)


def _integer(name, default, low, high):
    try:
        value = int(os.environ.get(name, default))
    except ValueError:
        return default
    return max(low, min(value, high))


@dataclass(frozen=True)
class Config:
    server: Path
    completion: Path
    llm_model: Path
    whisper: Path
    whisper_model: Path
    piper: Path
    piper_model: Path
    threads: int
    port: int
    llm_mode: str

    @classmethod
    def from_env(cls):
        tools = Path(os.environ.get("MIRROR_TOOLS", "~/ryze-tools")).expanduser()
        models = Path(os.environ.get("MIRROR_MODELS", "~/ryze-models")).expanduser()
        llama = tools / "llama.cpp/build/bin"
        mode = os.environ.get("MIRROR_LLM_MODE", "auto").lower()
        return cls(
            _envpath("MIRROR_LLAMA_SERVER", llama / "llama-server", "llama-server"),
            _envpath("MIRROR_LLAMA_COMPLETION", llama / "llama-completion", "llama-completion"),
            _envpath("MIRROR_LLM_MODEL", models / "llm/Qwen3.5-2B-Q4_K_M.gguf"),
            _envpath("MIRROR_WHISPER_BIN", tools / "whisper.cpp/build/bin/whisper-cli", "whisper-cli"),
            _envpath("MIRROR_WHISPER_MODEL", models / "stt/ggml-base.bin"),
            _envpath("MIRROR_PIPER_BIN", tools / "piper-env/bin/piper", "piper"),
            _envpath("MIRROR_PIPER_MODEL", models / "tts/en_US-lessac-medium.onnx"),
            _integer("MIRROR_AI_THREADS", min(8, os.cpu_count() or 4), 1, 64),
            _integer("MIRROR_LLAMA_PORT", 8091, 1024, 65535),
            mode if mode in {"auto", "cli", "server"} else "auto",
        )


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _terminate(proc):
    if proc is None:
        return
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(1)
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe:
            pipe.close()


def voice_bytes(encoded: str) -> bytes:
    """Accept a bounded 16 kHz mono PCM16 WAV, the sole browser upload format."""
    try:
        if len(encoded) > (MAX_WAV + 2) // 3 * 4:
            raise ValueError
        data = base64.b64decode(encoded, validate=True)
        if len(data) > MAX_WAV:
            raise ValueError
        with wave.open(io.BytesIO(data), "rb") as wav:
            frames = wav.getnframes()
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 16000):
                raise ValueError
            if not 1600 <= frames <= MAX_VOICE_FRAMES or len(wav.readframes(frames)) != 2 * frames:
                raise ValueError
    except (binascii.Error, wave.Error, EOFError, ValueError, TypeError, struct.error):
        raise RuntimeErrorMessage("Record a mono 16 kHz PCM16 WAV clip (0.1 to 30 seconds).") from None
    return data


class LocalAI:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or Config.from_env()
        self.stop = Stop()
        self._llm_lock = threading.Lock()
        self._stt_lock = threading.Lock()
        self._server_lock = threading.Lock()
        self._server: subprocess.Popen | None = None
        self._ready = threading.Event()
        self._warm: threading.Thread | None = None
        self._piper_warm: threading.Thread | None = None
        self.piper = Piper(self.cfg)

    def status(self) -> dict[str, bool]:
        return {
            "llm": self.cfg.llm_model.is_file() and (self._resident_ready() or self._cli_enabled()),
            "stt": self.cfg.whisper_model.is_file() and _executable(self.cfg.whisper),
            "tts": self.piper.available,
        }

    def _cli_enabled(self) -> bool:
        return self.cfg.llm_mode != "server" and _executable(self.cfg.completion)

    def _resident_ready(self) -> bool:
        process = self._server
        return self._ready.is_set() and process is not None and process.poll() is None

    def start(self):
        if self._warm is None and self.cfg.llm_mode != "cli":
            self._warm = threading.Thread(target=self._warm_llama, name="mirror-llama", daemon=True)
            self._warm.start()
        if self._piper_warm is None and self.piper.available:
            self._piper_warm = threading.Thread(target=self._warm_piper, name="mirror-piper-warm", daemon=True)
            self._piper_warm.start()

    def close(self):
        self.stop.cancel()
        if self._warm:
            self._warm.join(1)
        if self._piper_warm:
            self._piper_warm.join(1)
        with self._server_lock:
            _terminate(self._server)
            self._server = None
            self._ready.clear()
        self.piper.close()

    def _warn_llama_startup(self, reason: str):
        fallback = ("Using the llama-completion fallback"
                    if self._cli_enabled() and self.cfg.llm_model.is_file()
                    else "Local Qwen is unavailable (no CLI fallback)")
        log.warning("Resident llama.cpp startup failed: %s. %s.", reason, fallback)

    def _warm_llama(self):
        step = "loopback bind check"
        try:
            self.stop.check()
            if not self.cfg.llm_model.is_file():
                self._warn_llama_startup("Qwen model file is missing")
                return
            if not _executable(self.cfg.server):
                self._warn_llama_startup("llama-server is missing or not executable")
                return
            # No proxy and no externally reachable bind. Do not attach to an unknown process
            # if a manually selected runtime port is already in use.
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind(("127.0.0.1", self.cfg.port))
            step = "process launch"
            with self._server_lock:
                self.stop.check()
                self._server = subprocess.Popen([
                    str(self.cfg.server), "-m", str(self.cfg.llm_model), "-ngl", "0",
                    "-t", str(self.cfg.threads), "-c", "3072", "-np", "1",
                    "--host", "127.0.0.1", "--port", str(self.cfg.port), "--jinja",
                ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                process = self._server
            deadline = monotonic() + LLAMA_STARTUP_TIMEOUT
            while monotonic() < deadline and process.poll() is None:
                conn = http.client.HTTPConnection("127.0.0.1", self.cfg.port, timeout=0.4)
                try:
                    conn.request("GET", "/health")
                    with conn.getresponse() as response:
                        if (response.status == 200 and process.poll() is None
                                and json.loads(response.read(1024)).get("status") == "ok"):
                            self._ready.set()
                            return
                except (OSError, ValueError, AttributeError, http.client.HTTPException):
                    pass
                finally:
                    conn.close()
                self.stop.wait(0.12)
            self.stop.check()
            if (status := process.poll()) is not None:
                self._warn_llama_startup(f"llama-server reported exit status {status}")
            else:
                self._warn_llama_startup(f"health endpoint was not ready after {LLAMA_STARTUP_TIMEOUT} seconds")
        except Interrupted:
            pass
        except OSError as error:
            code = errno.errorcode.get(error.errno, type(error).__name__)
            self._warn_llama_startup(f"{step} failed ({code})")
        finally:
            if not self._ready.is_set():
                with self._server_lock:
                    _terminate(self._server)
                    self._server = None

    def _warm_piper(self):
        try:
            self.piper.speak("Hello.", self.stop)
        except (Interrupted, RuntimeErrorMessage):
            pass

    def transcribe(self, data: bytes, stop: Stop) -> str:
        if not self.status()["stt"]:
            raise RuntimeErrorMessage("Whisper and its base model are unavailable. Try typing instead.")
        # Whisper encodes 50 frames per second. The variable audio context keeps
        # computation focused on our short utterance, with 1.9 s of headroom.
        with wave.open(io.BytesIO(data), "rb") as recording:
            context = min(1500, max(256, recording.getnframes() // 320 + 96))
        with stop.hold(self._stt_lock):
            try:
                proc = subprocess.Popen([
                    str(self.cfg.whisper), "-m", str(self.cfg.whisper_model),
                    "-f", "-", "-l", "en", "-t", str(min(4, self.cfg.threads)),
                    "-np", "-nt", "-otxt", "-of", "-", "-ac", str(context),
                    "-bs", "1", "-bo", "1", "-nf", "-ng",
                ], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError:
                raise RuntimeErrorMessage("Could not start Whisper. Try typing instead.") from None
            try:
                deadline = monotonic() + 15
                pending = data
                while monotonic() < deadline:
                    stop.check()
                    try:
                        out, _ = proc.communicate(pending, timeout=0.1)
                        break
                    except subprocess.TimeoutExpired:
                        pending = None
                else:
                    raise RuntimeErrorMessage("Whisper timed out. Try typing instead.")
                if proc.returncode != 0:
                    raise RuntimeErrorMessage("Whisper could not read the recording.")
            finally:
                _terminate(proc)
        transcript = " ".join(out.decode(errors="replace").split()).strip()
        if not 1 <= len(transcript) <= 600 or transcript.startswith(("[", "(")) or not re.search(r"\w", transcript):
            raise RuntimeErrorMessage("I didn't catch that. Speak again or type.")
        return transcript

    def completion(self, prompt: str, stop: Stop, transport: list[str]) -> Iterator[str]:
        with stop.hold(self._llm_lock):
            if self.cfg.llm_mode != "cli" and self._warm and self._warm.is_alive():
                # Short grace for the launch warm-up; while loading, prefer a single
                # cold generation over a long unavailable wait for the default mode.
                wait_for = 20 if self.cfg.llm_mode == "server" else 3
                deadline = monotonic() + wait_for
                while not self._ready.is_set() and self._warm.is_alive() and monotonic() < deadline:
                    stop.wait(0.05)
            if self._resident_ready():
                transport.append("llama-server")
                yield from self._server_tokens(prompt, stop)
                return
            if self._cli_enabled() and self.cfg.llm_model.is_file():
                transport.append("llama-completion")
                yield from self._cli_tokens(prompt, stop)
                return
            raise RuntimeErrorMessage("Local Qwen is unavailable. Check the model and llama.cpp paths.")

    def _server_tokens(self, prompt, stop):
        conn = http.client.HTTPConnection("127.0.0.1", self.cfg.port, timeout=12)
        payload = json.dumps({
            "prompt": prompt, "n_predict": 96, "temperature": 0.2, "stream": True,
            "cache_prompt": True, "stop": ["<|im_end|>", "<|im_start|>"],
        }).encode()
        deadline = monotonic() + 25
        try:
            conn.connect()
            sock = conn.sock

            def disconnect():
                try:
                    if sock:
                        sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            with stop.interrupt_with(disconnect):
                conn.request("POST", "/completion", payload, {"Content-Type": "application/json"})
                with conn.getresponse() as response:
                    if response.status != 200:
                        raise RuntimeErrorMessage("The local Qwen runtime rejected the request.")
                    while monotonic() < deadline:
                        stop.check()
                        line = response.readline(65_536)
                        if not line:
                            break
                        if not line.startswith(b"data:"):
                            continue
                        event = json.loads(line[5:])
                        if event.get("error"):
                            raise RuntimeErrorMessage("The local Qwen runtime could not finish.")
                        token = event.get("content")
                        if isinstance(token, str) and token:
                            yield token
                        if event.get("stop"):
                            return
                    raise RuntimeErrorMessage("The local Qwen stream ended early.")
        except (OSError, ValueError, AttributeError, http.client.HTTPException):
            stop.check()
            raise RuntimeErrorMessage("The local Qwen connection failed.") from None
        finally:
            conn.close()

    def _cli_tokens(self, prompt, stop):
        # Keep prompt contents out of process listings and remove the private file
        # on all exits. The CLI fallback loads the model per request.
        with tempfile.TemporaryDirectory(prefix="mirror-qwen-") as working:
            prompt_file = Path(working) / "prompt"
            prompt_file.write_text(prompt, encoding="utf-8")
            try:
                proc = subprocess.Popen([
                    str(self.cfg.completion), "-m", str(self.cfg.llm_model), "-f", str(prompt_file),
                    "--no-conversation", "--no-display-prompt", "--no-escape", "--no-warmup", "--simple-io",
                    "-ngl", "0", "-c", "3072", "-n", "96", "--temp", "0.2", "-t", str(self.cfg.threads),
                ], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError:
                raise RuntimeErrorMessage("Could not start llama-completion.") from None
            try:
                decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
                pending = ""
                deadline = monotonic() + 30
                while monotonic() < deadline:
                    data = _read_pipe(proc.stdout, deadline, stop)
                    if not data:
                        pending += decoder.decode(b"", final=True)
                        if pending.strip():
                            yield pending
                        if proc.wait(1) != 0:
                            raise RuntimeErrorMessage("llama-completion did not finish.")
                        return
                    pending += decoder.decode(data)
                    if QWEN_END_MARKER in pending:
                        text, _, _ = pending.partition(QWEN_END_MARKER)
                        if text.rstrip():
                            yield text.rstrip()
                        return
                    # Keep only a possible partial terminal sentinel, not the last
                    # whole line (the CLI writes tokens before line endings).
                    tail = max((n for n in range(1, len(QWEN_END_MARKER))
                                if pending.endswith(QWEN_END_MARKER[:n])), default=0)
                    if len(pending) > tail:
                        text, pending = (pending[:-tail], pending[-tail:]) if tail else (pending, "")
                        yield text
                raise RuntimeErrorMessage("llama-completion timed out.")
            except (OSError, subprocess.TimeoutExpired):
                stop.check()
                raise RuntimeErrorMessage("The local llama-completion process failed.") from None
            finally:
                _terminate(proc)


def _read_pipe(pipe, deadline, stop):
    while monotonic() < deadline:
        stop.check()
        if select.select([pipe], [], [], min(0.05, max(0, deadline - monotonic())))[0]:
            return os.read(pipe.fileno(), 8192)
    raise RuntimeErrorMessage("A local model stopped responding.")


class Piper:
    """Keep one existing Piper CLI loaded; each line writes a completed WAV."""

    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._proc = None
        self._scratch = None

    @property
    def available(self):
        return (_executable(self.cfg.piper) and self.cfg.piper_model.is_file()
                and Path(f"{self.cfg.piper_model}.json").is_file())

    def _process(self):
        if self._proc and self._proc.poll() is None:
            return self._proc
        self._reset()
        self._scratch = tempfile.TemporaryDirectory(prefix="mirror-piper-")
        self._proc = subprocess.Popen([
            str(self.cfg.piper), "--model", str(self.cfg.piper_model), "--output-dir", self._scratch.name,
        ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, bufsize=0)
        return self._proc

    def _reset(self):
        _terminate(self._proc)
        self._proc = None
        if self._scratch:
            self._scratch.cleanup()
            self._scratch = None

    def close(self):
        with self._lock:
            self._reset()

    def speak(self, text: str, stop: Stop) -> bytes:
        if not self.available:
            raise RuntimeErrorMessage("Piper and its local voice are unavailable.")
        text = " ".join(text.split())
        if not text or len(text) > 420:
            raise RuntimeErrorMessage("The speech segment is too long.")
        with stop.hold(self._lock):
            try:
                proc = self._process()
                proc.stdin.write((text + "\n").encode())
                deadline = monotonic() + 10
                pending = b""
                while data := _read_pipe(proc.stderr, deadline, stop):
                    lines = (pending + data).split(b"\n")
                    pending = lines.pop()[-8192:]
                    for line in lines:
                        # Piper 1.9.x confirms a fully closed WAV through its
                        # completion log. The private dir and numeric filename
                        # are controlled by the subprocess, never by model text.
                        if result := re.search(rb"\bWrote .*/([0-9]+\.wav)\s*$", line):
                            path = Path(self._scratch.name) / result[1].decode("ascii")
                            with path.open("rb") as audio:
                                wav_bytes = audio.read(MAX_SYNTH_WAV + 1)
                            path.unlink()
                            if len(wav_bytes) > MAX_SYNTH_WAV:
                                raise RuntimeErrorMessage("The synthesized audio exceeded the limit.")
                            with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
                                if wav.getnframes() <= 0:
                                    raise RuntimeErrorMessage("Piper returned an empty recording.")
                            return wav_bytes
                raise RuntimeErrorMessage("The local Piper process stopped.")
            except (OSError, EOFError, wave.Error):
                self._reset()
                raise RuntimeErrorMessage("The local Piper process could not synthesize speech.") from None
            except (RuntimeErrorMessage, Interrupted):
                # If interrupted with an outstanding request, a fresh process
                # prevents that recording from being returned for the next turn.
                self._reset()
                raise
