"""P0 behavior checks with temporary storage and in-memory HTTP connections."""

import io
import json
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path

from mirror.server import LocalApp, assistant_payload, handler_for
from mirror.state import Store, ValidationError
from mirror.weather import FRESH_SECONDS, ForecastCache, normalize_forecast


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.sqlite3"
        self.store = Store(self.path)

    def test_demo_rows_are_labeled_and_seeded_only_once(self):
        first = self.store.snapshot()
        self.assertTrue(first["tasks"] and first["events"])
        self.assertTrue(all(row["demo"] for row in first["tasks"] + first["events"]))
        self.assertEqual(first, Store(self.path).snapshot())
        empty = Store(self.path.with_name("empty.sqlite3"), demo=False).snapshot()
        self.assertEqual([], empty["tasks"])
        self.assertEqual([], empty["events"])

    def test_manual_items_and_settings_persist_and_widget_reset_is_independent(self):
        self.store.update_settings({
            "mode": "morning", "distance": 10,
            "widgets": {"clock": "expanded", "tasks": "compact"},
        })
        self.store.update_settings({"widgets": {"clock": None, "weather": "hidden"}})
        self.store.add_task({"title": "Write grant", "priority": True, "due": "2026-12-24T09:00:00-05:00"})
        self.store.add_event({"title": "Review deadline", "start": "2026-12-23T09:30:00-05:00"})
        task = next(task for task in self.store.snapshot()["tasks"] if not task["demo"])
        self.store.update_task(task["id"], {"done": True})
        reopened = Store(self.path, demo=False).snapshot()
        self.assertEqual("morning", reopened["settings"]["mode"])
        self.assertEqual(10, reopened["settings"]["distance"])
        self.assertEqual({"tasks": "compact", "weather": "hidden"}, reopened["settings"]["widgets"])
        task = next(task for task in reopened["tasks"] if not task["demo"])
        self.assertTrue(task["done"])
        self.assertTrue(task["priority"])
        self.assertEqual("2026-12-24T14:00:00Z", task["due"])
        event = next(event for event in reopened["events"] if not event["demo"])
        self.assertEqual("2026-12-23T14:30:00Z", event["start"])

    def test_reject_invalid_settings_and_dates_without_mutating(self):
        before = self.store.snapshot()
        for patch in (
            {"distance": True}, {"distance": 101}, {"accent": "red"},
            {"mode": "time-travel"}, {"widgets": {"unregistered": "expanded"}},
            {"location": {"name": "Home", "latitude": 90, "longitude": float("nan")}},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                self.store.update_settings(patch)
        with self.assertRaises(ValidationError):
            self.store.add_event({"title": "Meeting", "start": "2026-12-24T09:00:00"})
        self.assertEqual(before, self.store.snapshot())

    def test_assistant_only_mutates_allowlisted_fields_and_undo_is_one_step(self):
        self.store.apply_action("one", {"kind": "widget", "widget": "calendar", "state": "expanded"})
        self.store.update_settings({"mode": "productivity", "widgets": {"tasks": "hidden"}})
        with self.assertRaises(ValidationError):
            self.store.apply_action("two", {"kind": "undo"})
        self.store.apply_action("one", {"kind": "undo"})
        settings = self.store.snapshot()["settings"]
        self.assertEqual({"tasks": "hidden"}, settings["widgets"])
        self.assertEqual("productivity", settings["mode"])
        for forbidden in (
            {"kind": "undo"}, {"kind": "delete", "widget": "tasks"},
            {"kind": "widget", "widget": "calendar", "state": "expanded", "code": "invalid"},
            {"kind": "widget", "widget": "calendar", "state": "expanded", "temporary": True},
            {"kind": "mode", "mode": "invalid"},
        ):
            with self.subTest(action=forbidden), self.assertRaises(ValidationError):
                self.store.apply_action("one", forbidden)

    def test_undo_never_overwrites_changed_manual_setting(self):
        self.store.apply_action("test", {"kind": "mode", "mode": "productivity"})
        self.store.update_settings({"mode": "ambient"})
        with self.assertRaises(ValidationError):
            self.store.apply_action("test", {"kind": "undo"})
        self.assertEqual("ambient", self.store.snapshot()["settings"]["mode"])


def forecast_payload():
    return {
        "daily": {
            "time": ["2026-12-22", "2026-12-23"], "temperature_2m_max": [6, 5.1],
            "temperature_2m_min": [0, -2], "weather_code": [3, 71],
        },
        "current": {"temperature_2m": 4.3, "apparent_temperature": 1.4, "weather_code": 3},
    }


class WeatherTests(unittest.TestCase):
    def test_normalization_is_celsius_only_and_preserves_forecast_codes(self):
        result = normalize_forecast(forecast_payload(), datetime(2026, 12, 22, 12, tzinfo=UTC))
        self.assertEqual("Open-Meteo", result["source"])
        self.assertEqual(4.3, result["temperature"])
        self.assertEqual(
            {"date": "2026-12-23", "high": 5.1, "low": -2, "code": 71}, result["forecast"][1],
        )
        malformed = forecast_payload()
        malformed["daily"]["time"].pop()
        with self.assertRaises(ValueError):
            normalize_forecast(malformed, datetime.now(UTC))

    def test_offline_reports_unavailable_without_cross_location_stale_data(self):
        now = [1.0]
        fetches = []

        def fetch(lat, lon):
            fetches.append((lat, lon))
            if len(fetches) != 1:
                raise OSError("offline")
            return normalize_forecast(forecast_payload(), datetime.now(UTC))

        weather = ForecastCache(fetch, clock=lambda: now[0])
        location = {"latitude": 40.7, "longitude": -74.0}
        result = None
        for _ in range(100):
            result = weather.get(location)
            if result is not None:
                break
            time.sleep(0.005)
        self.assertIsNotNone(result)
        self.assertFalse(result["stale"])
        now[0] += FRESH_SECONDS + 1
        self.assertTrue(weather.get(location)["stale"])
        self.assertIsNone(weather.get({"latitude": 10, "longitude": 20}))


class FakeAssistant:
    closed = False
    cancelled = None
    streamed = None

    def status(self):
        return {"llm": False, "stt": False, "tts": False}

    def cancel(self, session, turn):
        self.cancelled = (session, turn)

    def stream(self, payload, state, apply_action):
        self.streamed = (payload["session"], payload["turn"])
        try:
            action = {"kind": "widget", "widget": "weather", "state": "expanded"}
            apply_action(action)
            yield {"type": "action", "action": action}
            yield {"type": "delta", "text": "test only"}
            yield {"type": "done"}
        finally:
            self.closed = True


class DisabledWeather:
    def get(self, _location):
        return None


class HTTPTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.store = Store(root / "store.db", demo=False)
        self.assistant = FakeAssistant()
        web = root / "web"
        web.mkdir()
        (web / "index.html").write_text("<title>Mirror test</title>")
        (web / "dist").mkdir()
        (web / "dist" / "dashboard.js").write_text("export {};")
        app = LocalApp(self.store, self.assistant, DisabledWeather(), web)
        self.handler = handler_for(app, 8765)

    def request(self, method, path, *, body=None, host="localhost:8765", origin=None):
        payload = json.dumps(body).encode() if body is not None else b""
        headers = [f"{method} {path} HTTP/1.1", f"Host: {host}"]
        if body is not None:
            headers.extend(["Content-Type: application/json", f"Content-Length: {len(payload)}"])
        if origin:
            headers.append(f"Origin: {origin}")
        raw = "\r\n".join([*headers, "", ""]).encode() + payload
        result = io.BytesIO()

        class InMemoryHandler(self.handler):
            def setup(self):
                self.rfile = io.BytesIO(raw)
                self.wfile = result

            def finish(self):
                pass

            def log_message(self, *_):
                pass

        InMemoryHandler(None, ("127.0.0.1", 123), None)
        header, content = result.getvalue().split(b"\r\n\r\n", 1)
        return int(header.split()[1]), header, content

    def test_settings_url_shared_and_cross_origin_mutation_blocked(self):
        code, _, home = self.request("GET", "/")
        self.assertEqual(200, code)
        self.assertEqual(home, self.request("GET", "/settings")[2])
        self.assertEqual(200, self.request("GET", "/dashboard.js")[0])
        self.assertEqual(404, self.request("GET", "/dist/dashboard.js")[0])
        self.assertEqual(404, self.request("GET", "/%2e%2e/mirror/server.py")[0])
        self.assertEqual(403, self.request("GET", "/api/state", host="untrusted.invalid:8765")[0])
        self.assertEqual(403, self.request("PATCH", "/api/settings", body={"mode": "morning"},
                                           origin="http://untrusted.invalid")[0])
        self.assertEqual("auto", self.store.snapshot()["settings"]["mode"])
        code, _, content = self.request("PATCH", "/api/settings", body={"mode": "morning"},
                                        origin="http://localhost:8765")
        self.assertEqual(200, code)
        self.assertEqual("morning", json.loads(content)["settings"]["mode"])

    def test_api_mutations_reject_missing_and_invalid_inputs(self):
        self.assertEqual(422, self.request("POST", "/api/tasks", body={"title": ""})[0])
        self.assertEqual(404, self.request("PATCH", "/api/tasks/nonexistent", body={"done": True})[0])
        self.assertEqual(201, self.request("POST", "/api/tasks", body={"title": "Complete tests"})[0])
        code, _, content = self.request("GET", "/api/state")
        self.assertEqual(200, code)
        self.assertEqual("Complete tests", json.loads(content)["tasks"][0]["title"])

    def test_assistant_stream_contract_action_application_and_cancel(self):
        turn = {"session": "test-session", "turn": "test-turn"}
        code, headers, content = self.request("POST", "/api/assistant",
                                               body={**turn, "text": "Expand weather", "speak": False})
        self.assertEqual(200, code)
        self.assertIn(b"text/event-stream", headers)
        events = [json.loads(line[6:]) for line in content.splitlines() if line.startswith(b"data: ")]
        self.assertEqual(["action", "delta", "done"], [event["type"] for event in events])
        self.assertTrue(self.assistant.closed)
        self.assertEqual("expanded", self.store.snapshot()["settings"]["widgets"]["weather"])
        self.assertEqual(200, self.request("POST", "/api/assistant/cancel", body=turn)[0])
        self.assertEqual(("test-session", "test-turn"), self.assistant.streamed)
        self.assertEqual(self.assistant.streamed, self.assistant.cancelled)

    def test_assistant_endpoints_require_bounded_session_and_turn(self):
        for invalid in (
            {"session": "test"}, {"turn": "test"}, {"session": "", "turn": "test"},
            {"session": "test", "turn": "../escape"}, {"session": "test", "turn": 10},
            {"session": "S" * 101, "turn": "test"}, {"session": "test", "turn": "T" * 101},
        ):
            with self.subTest(ids=invalid):
                self.assertEqual(422, self.request("POST", "/api/assistant",
                                                   body={**invalid, "text": "Hello", "speak": False})[0])
                self.assertEqual(422, self.request("POST", "/api/assistant/cancel", body=invalid)[0])
        self.assertIsNone(self.assistant.streamed)
        self.assertIsNone(self.assistant.cancelled)

    def test_audio_request_shape_validates_size_and_exclusivity_before_dispatch(self):
        valid = {"audio": "d2F2ZQ==", "session": "test", "turn": "test-turn", "speak": True}
        self.assertEqual(valid, assistant_payload(valid))
        for invalid in (
            {**valid, "text": "both"}, {**valid, "audio": 6}, {**valid, "audio": ""},
            {**valid, "audio": "A" * 1_280_137},
        ):
            with self.subTest(payload=invalid.keys()), self.assertRaises(ValidationError):
                assistant_payload(invalid)


if __name__ == "__main__":
    unittest.main()
