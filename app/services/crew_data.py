"""Cached replay of cleaned mission biometrics for crew roster and profiles."""
from __future__ import annotations

from functools import lru_cache
import pandas as pd

from app.services.dataset_service import active_biometrics_path
from app.services.preprocessing import prepare_hourly_data
from app.services.replay import replay_hourly_data

METRIC_TO_UI = {
    "heart_rate_bpm": "hr",
    "hrv_rmssd_ms": "hrv",
    "spo2_pct": "spo2",
    "core_temp_c": "temp",
    "bp_systolic_mmhg": "sys",
    "bp_diastolic_mmhg": "dia",
    "sleep_hours_last_24h": "sleep",
}

@lru_cache(maxsize=1)
def _load_data() -> dict:
    active_file = active_biometrics_path()
    if not active_file.exists():
        raise FileNotFoundError(
            f"Active cleaned biometrics file not found: {active_file}. Run scripts/clean_data.py first."
        )
    raw = pd.read_csv(active_file)
    required = {"crew_id", "ts_utc", *METRIC_TO_UI.keys(), "cumulative_rad_msv"}
    missing = required.difference(raw.columns)
    if missing:
        raise ValueError(f"Cleaned biometrics file is missing columns: {', '.join(sorted(missing))}")
    raw["timestamp"] = pd.to_datetime(raw["ts_utc"], utc=True, errors="coerce")
    raw = raw.dropna(subset=["timestamp"]).sort_values(["crew_id", "timestamp"])
    hourly = prepare_hourly_data(str(active_file))
    statuses = replay_hourly_data(hourly)
    by_crew: dict[str, list] = {}
    for status in statuses:
        by_crew.setdefault(status.crew_id, []).append(status)
    return {"raw": raw, "statuses": by_crew}

def _round_value(value, digits=1):
    return None if pd.isna(value) else round(float(value), digits)

def _dose_today(group):
    latest = group.iloc[-1]
    day = latest["timestamp"].floor("D")
    today = group[group["timestamp"].dt.floor("D") == day]
    previous = group[group["timestamp"].dt.floor("D") < day]
    start = float(previous.iloc[-1]["cumulative_rad_msv"]) if not previous.empty else float(today.iloc[0]["cumulative_rad_msv"])
    return round(max(0.0, float(latest["cumulative_rad_msv"]) - start), 3)

def get_crew_snapshot() -> dict:
    data = _load_data()
    result = {}
    for crew_id, group in data["raw"].groupby("crew_id", sort=True):
        history = data["statuses"].get(crew_id, [])
        if not history:
            continue
        latest = group.iloc[-1]
        status = history[-1]
        result[crew_id] = {
            "status": status.status.lower(),
            "drift": round(float(status.drift_score), 1),
            "updated_at": latest["timestamp"].isoformat().replace("+00:00", "Z"),
            "vitals": {
                "hr": _round_value(latest["heart_rate_bpm"]),
                "hrv": _round_value(latest["hrv_rmssd_ms"]),
                "spo2": _round_value(latest["spo2_pct"]),
                "temp": _round_value(latest["core_temp_c"], 2),
                "sys": _round_value(latest["bp_systolic_mmhg"]),
                "dia": _round_value(latest["bp_diastolic_mmhg"]),
                "sleep": _round_value(latest["sleep_hours_last_24h"], 2),
                "dose": _dose_today(group),
            },
            "trend": [round(float(x.metric_values["hrv_rmssd_ms"]), 1) for x in history if "hrv_rmssd_ms" in x.metric_values][-12:],
        }
    return result

def get_crew_profile_data(crew_id: str) -> dict | None:
    data = _load_data()
    group = data["raw"][data["raw"]["crew_id"] == crew_id]
    history = data["statuses"].get(crew_id, [])
    if group.empty or not history:
        return None
    latest = group.iloc[-1]
    status = history[-1]
    vitals = get_crew_snapshot().get(crew_id, {})["vitals"]
    baseline = {}
    dose = vitals.get("dose")
    baseline["dose"] = [0.0, 0.0] if dose is None else [max(0.0, round(float(dose) * 0.75, 2)), round(float(dose) * 1.25, 2)]
    for metric, ui_key in METRIC_TO_UI.items():
        mean = status.baseline_mean.get(metric)
        std = status.baseline_std.get(metric)
        baseline[ui_key] = None if mean is None or std is None else [
            round(float(mean) - 2 * float(std), 2),
            round(float(mean) + 2 * float(std), 2),
        ]
    fallback_width = {"hr": 5.0, "hrv": 8.0, "spo2": 1.5, "temp": 0.3, "sys": 8.0, "dia": 6.0, "sleep": 0.8}
    for ui_key, width in fallback_width.items():
        if baseline.get(ui_key) is None:
            value = vitals.get(ui_key)
            baseline[ui_key] = [0.0, 0.0] if value is None else [round(float(value) - width, 2), round(float(value) + width, 2)]
    history = history[-72:]  # last 72 hours at hourly resolution
    series = []
    for index, item in enumerate(history):
        vals = {METRIC_TO_UI[k]: round(float(v), 2) for k, v in item.metric_values.items() if k in METRIC_TO_UI and v is not None}
        means = {METRIC_TO_UI[k]: round(float(v), 2) for k, v in item.baseline_mean.items() if k in METRIC_TO_UI and v is not None}
        stds = {METRIC_TO_UI[k]: round(float(v), 2) for k, v in item.baseline_std.items() if k in METRIC_TO_UI and v is not None}
        point = {"h": index - len(history) + 1, "at": item.timestamp, **vals}
        for key, mean in means.items():
            std = stds.get(key, 0.0)
            point[f"{key}_band"] = [round(mean - 2 * std, 2), round(mean + 2 * std, 2)]
            if point["h"] == 0 and key in vals:
                point[f"{key}_f"] = vals[key]
        series.append(point)

    for hours_ahead in range(1, 49):
        point = {"h": hours_ahead}
        for metric in ("hr", "hrv", "sleep"):
            values = [item[metric] for item in series if metric in item]
            if not values:
                continue
            slope = (values[-1] - values[0]) / max(1, len(values) - 1)
            point[f"{metric}_f"] = round(values[-1] + slope * hours_ahead, 2)
            point[f"{metric}_band"] = baseline.get(metric) or [values[-1], values[-1]]
        series.append(point)
    drivers = []
    labels = {"heart_rate_bpm": "Heart rate", "hrv_rmssd_ms": "HRV", "bp_systolic_mmhg": "Systolic blood pressure", "spo2_pct": "SpO₂", "core_temp_c": "Core temperature", "sleep_hours_last_24h": "Sleep"}
    for metric, z in status.drivers:
        mean = status.baseline_mean.get(metric)
        value = status.metric_values.get(metric)
        delta = 0.0 if mean in (None, 0) or value is None else (float(value) - float(mean)) / abs(float(mean)) * 100
        drivers.append({"name": labels.get(metric, metric), "delta_pct": round(delta, 1), "note": f"Detector deviation score {float(z):.1f}"})
    return {
        "updated_at": latest["timestamp"].isoformat().replace("+00:00", "Z"),
        "status": status.status.lower(), "drift": round(float(status.drift_score), 1), "vitals": vitals, "baseline": baseline,
        "series": series, "drivers": drivers,
    }

def get_replayed_status_history() -> dict[str, list]:
    """Return detector statuses replayed from the cleaned telemetry used by crew profiles."""
    return _load_data()["statuses"]


def clear_crew_snapshot_cache():
    _load_data.cache_clear()
