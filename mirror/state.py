"""Validated dashboard state and local persistence."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4

MODES = ("ambient", "morning", "productivity", "assistant")
WIDGETS = ("clock", "weather", "calendar", "tasks", "deadlines", "briefing")
WIDGET_STATES = ("hidden", "compact", "standard", "expanded")
DEFAULT_SETTINGS = {
    "mode": "auto",
    "distance": 50,
    "accent": "#95ead5",
    "widgets": {},
    "location": {"name": "New York, NY", "latitude": 40.7128, "longitude": -74.0060},
}
MAX_ROWS = 512


class ValidationError(ValueError):
    """A request with invalid user-provided data."""


class MissingItem(LookupError):
    """A referenced local item does not exist."""


def object_fields(value: object, allowed: set[str], *, required: set[str] | None = None) -> dict:
    if not isinstance(value, dict) or set(value) - allowed:
        raise ValidationError("Unexpected fields or invalid JSON object.")
    if required and not required <= value.keys():
        raise ValidationError("Required fields are missing.")
    return value


def label(value: object, field: str, limit: int = 120) -> str:
    if not isinstance(value, str) or not (1 <= len(value.strip()) <= limit):
        raise ValidationError(f"{field} must be 1–{limit} characters.")
    value = value.strip()
    if any(ord(character) < 32 or 0xD800 <= ord(character) <= 0xDFFF for character in value):
        raise ValidationError(f"{field} cannot contain control or invalid Unicode characters.")
    return value


def number(value: object, field: str, low: float, high: float) -> float:
    # Bounds also reject infinities, NaN, and very large integers without coercion.
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValidationError(f"{field} must be between {low} and {high}.")
    return float(value)


def boolean(value: object, field: str) -> bool:
    if type(value) is not bool:
        raise ValidationError(f"{field} must be true or false.")
    return value


def timestamp(value: object, field: str) -> str:
    if not isinstance(value, str) or len(value) > 40 or "T" not in value:
        raise ValidationError(f"{field} requires an ISO timestamp with a timezone.")
    try:
        instant = datetime.fromisoformat(value)
        if instant.tzinfo is None:
            raise ValueError
        return instant.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (ValueError, OverflowError) as exc:
        raise ValidationError(f"{field} requires an ISO timestamp with a timezone.") from exc


def settings_patch(value: object, *, voice: bool = False) -> dict:
    fields = {"mode", "widgets"} if voice else set(DEFAULT_SETTINGS)
    patch = dict(object_fields(value, fields))
    if "mode" in patch and patch["mode"] not in (*MODES, "auto"):
        raise ValidationError("Unknown display mode.")
    if "distance" in patch:
        patch["distance"] = number(patch["distance"], "Distance", 0, 100)
    if "accent" in patch:
        accent = patch["accent"]
        if not isinstance(accent, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
            raise ValidationError("Accent must be a six-digit hex color.")
        patch["accent"] = accent.lower()
    if "widgets" in patch:
        widgets = object_fields(patch["widgets"], set(WIDGETS))
        if any(state is not None and state not in WIDGET_STATES for state in widgets.values()):
            raise ValidationError("Unknown widget state.")
    if "location" in patch:
        location = object_fields(
            patch["location"], {"name", "latitude", "longitude"},
            required={"name", "latitude", "longitude"},
        )
        patch["location"] = {
            "name": label(location["name"], "Place", 70),
            "latitude": number(location["latitude"], "Latitude", -90, 90),
            "longitude": number(location["longitude"], "Longitude", -180, 180),
        }
    return patch


def merge_settings(settings: dict, patch: dict) -> dict:
    result = {**settings, **patch}
    if "widgets" in patch:
        widgets = {**settings["widgets"], **patch["widgets"]}
        result["widgets"] = {key: state for key, state in widgets.items() if state is not None}
    return result


def task_values(value: object, *, creating: bool = False) -> dict:
    values = dict(object_fields(
        value, {"title", "done", "priority", "due"} - ({"done"} if creating else set()),
        required={"title"} if creating else None,
    ))
    if "title" in values:
        values["title"] = label(values["title"], "Task")
    for key in ("priority", "done"):
        if key in values:
            values[key] = boolean(values[key], key)
    if values.get("due") is not None:
        values["due"] = timestamp(values["due"], "Due date")
    return values


def row_json(row: sqlite3.Row, *flags: str) -> dict:
    result = dict(row)
    for flag in flags:
        result[flag] = bool(result[flag])
    return result


class Store:
    """Small local data store; each operation uses a bounded SQLite transaction."""

    def __init__(self, path: str | Path, *, demo: bool = True) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5)) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript("""
                CREATE TABLE IF NOT EXISTS settings (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, done INTEGER NOT NULL,
                    priority INTEGER NOT NULL, due TEXT, demo INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS event (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, start TEXT NOT NULL,
                    demo INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS undo (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    session TEXT NOT NULL, previous TEXT NOT NULL, applied TEXT NOT NULL
                );
            """)
        with self._transaction(write=True) as con:
            inserted = con.execute("INSERT OR IGNORE INTO settings VALUES (1, ?)", (
                json.dumps(DEFAULT_SETTINGS),
            )).rowcount
            if inserted and demo:
                self._seed(con)

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as con:
            con.row_factory = sqlite3.Row
            con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield con
                con.commit()
            except BaseException:
                con.rollback()
                raise

    @staticmethod
    def _seed(con: sqlite3.Connection) -> None:
        now = datetime.now().astimezone()

        def later(hours: int) -> str:
            return timestamp((now + timedelta(hours=hours)).isoformat(), "Demo date")

        tomorrow = (datetime.now() + timedelta(days=1)).date()
        morning = datetime.combine(tomorrow, time(hour=9)).astimezone()
        con.executemany("INSERT INTO task VALUES (?, ?, 0, ?, ?, 1)", [
            ("demo-brief", "Send the prototype brief", 1, later(5)),
            ("demo-desk", "Clear the desk for recording", 0, None),
            ("demo-slides", "Review the grant slides", 1, later(29)),
            ("demo-note", "Draft a follow-up note", 0, later(72)),
        ])
        con.executemany("INSERT INTO event VALUES (?, ?, ?, 1)", [
            ("demo-checkin", "Studio check-in", later(2)),
            ("demo-review", "Prototype review", later(4)),
            ("demo-focus", "Deep work block", timestamp(morning.isoformat(), "Demo date")),
        ])

    @staticmethod
    def _settings(con: sqlite3.Connection) -> dict:
        return json.loads(con.execute("SELECT data FROM settings WHERE singleton=1").fetchone()[0])

    @staticmethod
    def _save_settings(con: sqlite3.Connection, settings: dict) -> None:
        con.execute("UPDATE settings SET data=? WHERE singleton=1", (json.dumps(settings),))

    def snapshot(self) -> dict:
        with self._transaction() as con:
            return {
                "settings": self._settings(con),
                "tasks": [row_json(row, "done", "priority", "demo") for row in con.execute(
                    "SELECT * FROM task ORDER BY done ASC, priority DESC, due IS NULL, due, rowid"
                )],
                "events": [row_json(row, "demo") for row in con.execute(
                    "SELECT * FROM event ORDER BY start, rowid"
                )],
            }

    def update_settings(self, value: object) -> None:
        patch = settings_patch(value)
        with self._transaction(write=True) as con:
            self._save_settings(con, merge_settings(self._settings(con), patch))

    def add_task(self, value: object) -> None:
        values = task_values(value, creating=True)
        with self._transaction(write=True) as con:
            self._check_capacity(con, "task")
            con.execute("INSERT INTO task VALUES (?, ?, 0, ?, ?, 0)", (
                uuid4().hex, values["title"], values.get("priority", False), values.get("due"),
            ))

    def update_task(self, task_id: str, value: object) -> None:
        values = task_values(value)
        with self._transaction(write=True) as con:
            entry = con.execute("SELECT * FROM task WHERE id=?", (task_id,)).fetchone()
            if entry is None:
                raise MissingItem("Task not found.")
            task = {**dict(entry), **values}
            con.execute("UPDATE task SET title=?, done=?, priority=?, due=? WHERE id=?", (
                task["title"], task["done"], task["priority"], task["due"], task_id,
            ))

    def add_event(self, value: object) -> None:
        event = object_fields(value, {"title", "start"}, required={"title", "start"})
        title = label(event["title"], "Event")
        start = timestamp(event["start"], "Start time")
        with self._transaction(write=True) as con:
            self._check_capacity(con, "event")
            con.execute("INSERT INTO event VALUES (?, ?, ?, 0)", (uuid4().hex, title, start))

    @staticmethod
    def _check_capacity(con: sqlite3.Connection, table: str) -> None:
        # Table is chosen by the two internal callers, never by a client.
        if con.execute(f"SELECT count(*) FROM {table}").fetchone()[0] >= MAX_ROWS:
            raise ValidationError(f"This prototype supports up to {MAX_ROWS} items of this type.")

    def apply_action(self, session: str, value: object) -> None:
        # No assistant action can edit task data, execute code, or alter filesystem state.
        action = object_fields(value, {"kind", "widget", "state", "mode"}, required={"kind"})
        kind = action["kind"]
        with self._transaction(write=True) as con:
            current = self._settings(con)
            if kind == "undo":
                object_fields(action, {"kind"})
                entry = con.execute("SELECT * FROM undo WHERE singleton=1 AND session=?", (session,)).fetchone()
                if not entry:
                    raise ValidationError("No recent assistant change to undo.")
                expected = json.loads(entry["applied"])
                if merge_settings(current, expected) != current:
                    raise ValidationError("That setting has already changed; nothing was undone.")
                self._save_settings(con, merge_settings(current, json.loads(entry["previous"])))
                con.execute("DELETE FROM undo WHERE singleton=1")
                return
            if kind == "widget":
                object_fields(action, {"kind", "widget", "state"}, required={"widget", "state"})
                widget, state = action["widget"], action["state"]
                if widget not in WIDGETS or state not in WIDGET_STATES:
                    raise ValidationError("Unknown widget or widget state.")
                patch = {"widgets": {widget: state}}
                previous = {"widgets": {widget: current["widgets"].get(widget)}}
            elif kind == "mode":
                object_fields(action, {"kind", "mode"}, required={"mode"})
                patch = {"mode": action["mode"]}
                previous = {"mode": current["mode"]}
            else:
                raise ValidationError("Unknown assistant action.")
            clean = settings_patch(patch, voice=True)
            updated = merge_settings(current, clean)
            if updated != current:
                self._save_settings(con, updated)
                con.execute("INSERT OR REPLACE INTO undo VALUES (1, ?, ?, ?)", (
                    session, json.dumps(previous), json.dumps(clean),
                ))
