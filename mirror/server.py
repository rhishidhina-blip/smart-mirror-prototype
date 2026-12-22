"""Loopback-only Smart Mirror HTTP app and assistant event stream."""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections.abc import Callable, Iterator
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from .state import MissingItem, Store, ValidationError, boolean, label, object_fields
from .weather import ForecastCache

ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 1_350_000
MAX_WAV_BASE64 = 1_280_136
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/settings": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


class AssistantService(Protocol):
    def start(self) -> None: ...
    def close(self) -> None: ...
    def status(self) -> dict: ...
    def cancel(self, session: str, turn: str) -> None: ...
    def stream(
        self, payload: dict, state: dict, apply_action: Callable[[dict], None],
    ) -> Iterator[dict]: ...


class LocalApp:
    def __init__(
        self, store: Store, assistant: AssistantService, weather: ForecastCache,
        web: Path = ROOT / "web",
    ) -> None:
        self.store = store
        self.assistant = assistant
        self.weather = weather
        self.web = web

    def snapshot(self) -> dict:
        state = self.store.snapshot()
        state["weather"] = self.weather.get(state["settings"]["location"])
        state["ai"] = self.assistant.status()
        return state

    def assistant_events(self, payload: dict) -> Iterator[dict]:
        return self.assistant.stream(
            payload, self.snapshot(),
            lambda action: self.store.apply_action(payload["session"], action),
        )


def assistant_payload(value: object) -> dict:
    payload = dict(object_fields(
        value, {"text", "audio", "session", "turn", "speak", "briefing"},
        required={"session", "turn", "speak"},
    ))
    assistant_ids(payload)
    boolean(payload["speak"], "Speak")
    briefing = boolean(payload["briefing"], "Briefing") if "briefing" in payload else False
    if "audio" in payload and ("text" in payload or briefing):
        raise ValidationError("Provide audio or text, not both.")
    if "text" in payload:
        payload["text"] = label(payload["text"], "Message", 2_000)
    elif "audio" in payload:
        audio = payload["audio"]
        if not isinstance(audio, str) or not 1 <= len(audio) <= MAX_WAV_BASE64:
            raise ValidationError("Audio must be a base64 WAV recording of up to 30 seconds.")
    elif not briefing:
        raise ValidationError("A text, audio, or briefing request is required.")
    return payload


def assistant_ids(payload: dict) -> tuple[str, str]:
    for field in ("session", "turn"):
        value = payload[field]
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
            raise ValidationError(f"Invalid assistant {field}.")
    return payload["session"], payload["turn"]


class HTTPProblem(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class Handler(BaseHTTPRequestHandler):
    sys_version = ""
    server_version = "SmartMirror"
    app: LocalApp
    port: int

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PATCH(self) -> None:
        self._dispatch("PATCH")

    def _dispatch(self, method: str) -> None:
        try:
            self._check_origin(method)
            path = urlsplit(self.path).path
            if method == "GET" and path in STATIC:
                self._static(*STATIC[path])
            elif method == "GET" and (script := re.fullmatch(r"/([a-zA-Z0-9_-]+\.js)", path)):
                self._static(f"dist/{script[1]}", "text/javascript; charset=utf-8")
            elif method == "GET" and path == "/api/state":
                self._json(200, self.app.snapshot())
            elif method == "PATCH" and path == "/api/settings":
                self.app.store.update_settings(self._body())
                self._json(200, self.app.snapshot())
            elif method == "POST" and path == "/api/tasks":
                self.app.store.add_task(self._body())
                self._json(201, self.app.snapshot())
            elif method == "PATCH" and (match := re.fullmatch(r"/api/tasks/([a-z0-9-]{1,48})", path)):
                self.app.store.update_task(match[1], self._body())
                self._json(200, self.app.snapshot())
            elif method == "POST" and path == "/api/events":
                self.app.store.add_event(self._body())
                self._json(201, self.app.snapshot())
            elif method == "POST" and path == "/api/assistant/cancel":
                body = object_fields(self._body(), {"session", "turn"}, required={"session", "turn"})
                self.app.assistant.cancel(*assistant_ids(body))
                self._json(200, {"cancelled": True})
            elif method == "POST" and path == "/api/assistant":
                self._sse(assistant_payload(self._body()))
            else:
                raise HTTPProblem(404, "Not found.")
        except ValidationError as exc:
            self._json(422, {"error": str(exc)})
        except MissingItem as exc:
            self._json(404, {"error": str(exc)})
        except HTTPProblem as exc:
            self._json(exc.status, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except Exception:
            logging.exception("Smart Mirror request failed")
            self._json(500, {"error": "The local request failed."})

    def _check_origin(self, method: str) -> None:
        hosts = self.headers.get_all("Host") or []
        permitted = {f"localhost:{self.port}", f"127.0.0.1:{self.port}"}
        if self.port == 80:
            permitted.update({"localhost", "127.0.0.1"})
        if len(hosts) != 1 or hosts[0].lower() not in permitted:
            raise HTTPProblem(403, "Use the Smart Mirror loopback address.")
        if method != "GET":
            origins = self.headers.get_all("Origin") or []
            if (origins and origins != [f"http://{hosts[0].lower()}"]) or (
                self.headers.get("Sec-Fetch-Site") == "cross-site"
            ):
                raise HTTPProblem(403, "Cross-origin requests are not allowed.")

    def _body(self) -> dict:
        if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
            raise HTTPProblem(415, "An application/json request body is required.")
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
            raise HTTPProblem(411, "A valid Content-Length is required.")
        size = int(lengths[0])
        if size > MAX_BODY:
            raise HTTPProblem(413, "Request body too large.")
        raw = self.rfile.read(size)
        if len(raw) != size:
            raise HTTPProblem(400, "Incomplete request body.")
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise HTTPProblem(400, "Invalid JSON.") from exc
        if not isinstance(value, dict):
            raise HTTPProblem(400, "A JSON object is required.")
        return value

    def _headers(self, code: int, content_type: str, size: int | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        if size is not None:
            self.send_header("Content-Length", str(size))
        self.end_headers()

    def _json(self, code: int, value: dict) -> None:
        body = json.dumps(value, ensure_ascii=True, allow_nan=False).encode()
        self._headers(code, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def _static(self, filename: str, content_type: str) -> None:
        try:
            body = (self.app.web / filename).read_bytes()
        except FileNotFoundError as exc:
            raise HTTPProblem(503, "Frontend build not found; run ./run first.") from exc
        self._headers(200, content_type, len(body))
        self.wfile.write(body)

    def _sse(self, payload: dict) -> None:
        events = self.app.assistant_events(payload)
        self._headers(200, "text/event-stream; charset=utf-8")
        self.close_connection = True

        def event_line(event: dict) -> None:
            self.wfile.write(b"data: " + json.dumps(event, ensure_ascii=True, allow_nan=False).encode() + b"\n\n")
            self.wfile.flush()

        try:
            with closing(events):
                self.wfile.write(b": smart mirror\n\n")
                self.wfile.flush()
                for event in events:
                    event_line(event)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except ValidationError as exc:
            event_line({"type": "error", "message": str(exc)})
            event_line({"type": "done"})
        except Exception:
            logging.exception("Assistant stream failed")
            event_line({"type": "error", "message": "The local assistant request failed."})
            event_line({"type": "done"})


def handler_for(app: LocalApp, port_number: int) -> type[Handler]:
    class BoundHandler(Handler):
        port = port_number

    BoundHandler.app = app
    return BoundHandler


class LoopbackServer(ThreadingHTTPServer):
    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(15)
        return connection, address


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Smart Mirror dashboard.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", type=Path, default=ROOT / ".mirror-data" / "mirror.sqlite3")
    parser.add_argument("--no-demo", action="store_true", help="Start a new database without demo rows.")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")

    from .assistant import Assistant

    assistant = Assistant()
    app = LocalApp(Store(args.data, demo=not args.no_demo), assistant, ForecastCache())
    try:
        server = LoopbackServer(("127.0.0.1", args.port), handler_for(app, args.port))
    except OSError as exc:
        parser.exit(1, f"Cannot start the Smart Mirror loopback server: {exc}\n")
    with server:
        try:
            assistant.start()
            print(f"Smart Mirror: http://127.0.0.1:{args.port}  ·  Settings: /settings", flush=True)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            assistant.close()


if __name__ == "__main__":
    main()
