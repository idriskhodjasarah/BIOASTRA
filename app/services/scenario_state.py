"""Shared in-memory state for the admin-only emergency simulation."""
from __future__ import annotations

import hashlib
from threading import RLock
from uuid import uuid4

STEPS = [
    "Drift detected",
    "Status changed to Critical",
    "Biomarker drivers shown",
    "Supplies verified",
    "Protocol recommended",
    "Critical packet queued",
    "Packet jumped ahead of routine queue",
    "Link reopened",
    "Acknowledgement received",
]

_lock = RLock()
_active: dict | None = None


def _progress(run: dict, clock) -> tuple[float, int, list[int]]:
    elapsed = max(0.0, (clock.now() - run["started_at"]).total_seconds())
    blackout = run["during_blackout"]
    thresholds = [2, 4, 6, 8, 10, 12, 14, 30 if blackout else 16, 34 if blackout else 20]
    return elapsed, sum(elapsed >= point for point in thresholds), thresholds


def start(astronaut_id: str, pattern: str, during_blackout: bool, clock, astronaut_ids=None, scope="single") -> str:
    global _active
    scenario_id = f"SC-{uuid4().hex[:12]}"
    selected_ids = list(dict.fromkeys(astronaut_ids or [astronaut_id]))
    with _lock:
        _active = {
            "id": scenario_id,
            "astronaut_id": selected_ids[0],
            "astronaut_ids": selected_ids,
            "scope": scope,
            "pattern": pattern,
            "during_blackout": during_blackout,
            "started_at": clock.now(),
            "alert_id": None,
            "packet_id": None,
            "alert_ids": {},
            "packet_ids": {},
        }
    return scenario_id


def snapshot(clock) -> dict:
    with _lock:
        run = None if _active is None else dict(_active)
    if run is None:
        return {"running": False, "steps": [{"label": label, "done": False} for label in STEPS],
                "finished": False, "factor": clock.speed, "sim": 0}
    elapsed, done, _ = _progress(run, clock)
    return {
        "id": run["id"],
        "astronaut_id": run["astronaut_id"],
        "astronaut_ids": run.get("astronaut_ids", [run["astronaut_id"]]),
        "scope": run.get("scope", "single"),
        "crew_count": len(run.get("astronaut_ids", [run["astronaut_id"]])),
        "running": done < len(STEPS),
        "steps": [{"label": label, "done": index < done} for index, label in enumerate(STEPS)],
        "finished": done == len(STEPS),
        "factor": clock.speed,
        "sim": round(elapsed),
    }


def active_run(clock) -> dict | None:
    with _lock:
        run = None if _active is None else dict(_active)
    if run is None:
        return None
    elapsed, done, thresholds = _progress(run, clock)
    return {**run, "elapsed": elapsed, "done": done, "thresholds": thresholds}


def set_event_id(key: str, value: int | str) -> None:
    with _lock:
        if _active is not None:
            _active[key] = value


def set_event_ids(key: str, values: dict[str, int | str]) -> None:
    with _lock:
        if _active is not None:
            _active[key] = dict(values)


def health_overlay(astronaut_id: str, clock) -> dict | None:
    run = active_run(clock)
    selected_ids = run.get("astronaut_ids", [run["astronaut_id"]]) if run else []
    if run is None or astronaut_id not in selected_ids or run["done"] < 2:
        return None

    digest = hashlib.sha256(f"{run['id']}:{astronaut_id}".encode()).digest()
    person_factor = 0.8 + int.from_bytes(digest[:8], "big") / (2**64 - 1) * 0.4
    return {
        "status": "critical",
        "drift": round(4.2 * person_factor, 2),
        "vitals": {
            "hr": round(14 * person_factor, 1),
            "hrv_factor": round(1 - 0.45 * person_factor, 3),
            "sleep": round(4.6 - 2 * (person_factor - 1), 1),
        },
        "drivers": [
            {"name": "Heart-rate variability", "note": "Down vs personal baseline", "delta_pct": round(-42 * person_factor)},
            {"name": "Resting heart rate", "note": "Up vs personal baseline", "delta_pct": round(17 * person_factor)},
            {"name": "Sleep duration", "note": "Sleep debt rising", "delta_pct": round(-31 * person_factor)},
        ],
    }


def blackout_state(clock) -> dict | None:
    run = active_run(clock)
    if run is None or not run["during_blackout"] or run["done"] >= 8:
        return None
    remaining = max(0.0, run["thresholds"][7] - run["elapsed"])
    return {"state": "blackout", "blackout_ends_in_min": max(1, int((remaining + 59) // 60)),
            "next_window_in_min": max(1, int((remaining + 59) // 60))}


def event_ids() -> dict | None:
    with _lock:
        if _active is None:
            return None
        return {"alert_id": _active["alert_id"], "packet_id": _active["packet_id"]}


def reset() -> dict | None:
    global _active
    with _lock:
        previous = None if _active is None else dict(_active)
        _active = None
    return previous
