"""Open-Meteo adapter and a nonblocking per-location forecast cache."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from threading import Lock, Thread
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .state import number

OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
FRESH_SECONDS = 15 * 60
RETRY_SECONDS = 60
MAX_CACHE_ENTRIES = 8


def normalize_forecast(payload: dict, fetched_at: datetime) -> dict:
    daily, current = payload["daily"], payload["current"]

    def code(value: object) -> int:
        if type(value) is not int or not 0 <= value <= 99:
            raise ValueError("Invalid WMO weather code.")
        return value

    columns = [daily[key] for key in ("time", "temperature_2m_max", "temperature_2m_min", "weather_code")]
    rows = [
        {
            "date": date.fromisoformat(day).isoformat(),
            "high": number(high, "High", -100, 100),
            "low": number(low, "Low", -100, 100),
            "code": code(condition),
        }
        for day, high, low, condition in zip(*columns, strict=True)
    ]
    if not 1 <= len(rows) <= 4:
        raise ValueError("Invalid forecast length.")
    return {
        "source": "Open-Meteo",
        "temperature": number(current["temperature_2m"], "Temperature", -100, 100),
        "apparent": number(current["apparent_temperature"], "Apparent temperature", -100, 100),
        "code": code(current["weather_code"]),
        "updated": fetched_at.astimezone(UTC).isoformat(timespec="seconds"),
        "forecast": rows,
    }


def fetch_forecast(latitude: float, longitude: float) -> dict:
    query = urlencode({
        "latitude": latitude,
        "longitude": longitude,
        "current": "temperature_2m,weather_code,apparent_temperature",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
        "temperature_unit": "celsius",
        "timezone": "auto",
        "forecast_days": 4,
    })
    request = Request(f"{OPEN_METEO}?{query}", headers={"Accept": "application/json"})
    with urlopen(request, timeout=5) as response:
        raw = response.read(64_001)
    if len(raw) > 64_000:
        raise ValueError("Unexpected weather payload size.")
    return normalize_forecast(json.loads(raw), datetime.now(UTC))


@dataclass
class _Entry:
    value: dict | None = None
    expires: float = 0
    next_attempt: float = 0


class ForecastCache:
    """Retain the last real forecast on error; otherwise report unavailable."""

    def __init__(
        self, fetch: Callable[[float, float], dict] = fetch_forecast, *,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self._fetch = fetch
        self._clock = clock
        self._lock = Lock()
        self._entries: dict[tuple[float, float], _Entry] = {}
        self._inflight = False

    def get(self, location: dict) -> dict | None:
        key = (location["latitude"], location["longitude"])
        now = self._clock()
        with self._lock:
            if key not in self._entries and len(self._entries) >= MAX_CACHE_ENTRIES:
                self._entries.pop(next(iter(self._entries)))
            entry = self._entries.setdefault(key, _Entry())
            if now >= entry.next_attempt and not self._inflight:
                self._inflight = True
                Thread(target=self._refresh, args=(key, entry), daemon=True, name="weather").start()
            if entry.value is None:
                return None
            return {**entry.value, "stale": now >= entry.expires}

    def _refresh(self, key: tuple[float, float], entry: _Entry) -> None:
        result = None
        try:
            result = self._fetch(*key)
        except (OSError, KeyError, ValueError, TypeError):
            # Offline, upstream error, or unexpected data. Never synthesize a forecast.
            pass
        finally:
            with self._lock:
                now = self._clock()
                if result is None:
                    entry.next_attempt = now + RETRY_SECONDS
                else:
                    entry.value = result
                    entry.expires = entry.next_attempt = now + FRESH_SECONDS
                self._inflight = False
