"""Small cached client for NOAA SWPC's public alerts JSON feed.

The feed is a live alert feed, not a historical contact-plan API. Do not use
these live events to reinterpret old simulation timestamps.
"""
import json
import time
from urllib.request import Request, urlopen


class NoaaSwpcProvider:
    SCALES_URL = "https://services.swpc.noaa.gov/products/noaa-scales.json"

    def __init__(self, cache_seconds=300, timeout_seconds=5, opener=None):
        if cache_seconds < 0 or timeout_seconds <= 0:
            raise ValueError("Cache duration must be non-negative and timeout positive")
        self.cache_seconds = cache_seconds
        self.timeout_seconds = timeout_seconds
        self.opener = opener or urlopen
        self._cached_events = []
        self._last_fetch = 0.0

    @staticmethod
    def _parse_scales(payload):
        if not isinstance(payload, dict) or "0" not in payload:
            raise ValueError("Unexpected NOAA scales response")
        observed = payload["0"]
        radio = observed.get("R") or {}
        scale = radio.get("Scale")
        if scale is None:
            return []
        try:
            level = int(str(scale).removeprefix("R"))
        except ValueError:
            return []
        if level <= 0:
            return []
        return [{
            "severity": f"R{level}",
            "date": observed.get("DateStamp"),
            "time": observed.get("TimeStamp"),
            "text": radio.get("Text"),
            "scope": "HF_SUNLIT_SIDE",
        }]

    def get_active_blackouts(self):
        now = time.monotonic()
        if self._last_fetch and now - self._last_fetch < self.cache_seconds:
            return list(self._cached_events)

        request = Request(
            self.SCALES_URL,
            headers={"Accept": "application/json", "User-Agent": "BIOASTRA-DTN/1.0"},
        )
        with self.opener(request, timeout=self.timeout_seconds) as response:
            payload = json.loads(response.read().decode("utf-8"))

        self._cached_events = self._parse_scales(payload)
        self._last_fetch = now
        return list(self._cached_events)
