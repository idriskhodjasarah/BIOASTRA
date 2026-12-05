"""Crew roster and individual astronaut profile endpoints."""
import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app import auth, db
from app.services import scenario_state
from app.services.crew_data import get_crew_snapshot, get_crew_profile_data
from app.services.planner_service import PlannerService, get_planner_service

router = APIRouter(prefix="/api/crew", tags=["crew"])


class NotesUpdate(BaseModel):
    notes: str = Field(max_length=5000)


class CheckinBody(BaseModel):
    feeling: str = Field(min_length=1, max_length=40)
    symptoms: list[str] = Field(default_factory=list, max_length=20)
    note: str = Field(default="", max_length=2000)

    @field_validator("feeling")
    @classmethod
    def clean_feeling(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Choose how you are feeling.")
        return value

    @field_validator("symptoms")
    @classmethod
    def clean_symptoms(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value or len(value) > 80 for value in cleaned):
            raise ValueError("Each symptom must be between 1 and 80 characters.")
        return list(dict.fromkeys(cleaned))

@router.get("")
def list_crew(
    user=Depends(auth.current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
    service: PlannerService = Depends(get_planner_service),
):
    try:
        health = get_crew_snapshot()
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    astronauts = conn.execute("SELECT id, name, role FROM astronauts ORDER BY id").fetchall()
    if user["role"] == "astronaut":
        astronauts = [row for row in astronauts if row["id"] == user["astronaut_id"]]
    result = []
    for astronaut in astronauts:
        astronaut_id = astronaut["id"]
        current = health.get(astronaut_id)
        if current is None:
            continue
        current = dict(current)
        overlay = scenario_state.health_overlay(astronaut_id, service.clock)
        if overlay:
            vitals = dict(current["vitals"])
            vitals["hr"] = round((vitals.get("hr") or 0) + overlay["vitals"]["hr"], 1)
            vitals["hrv"] = round((vitals.get("hrv") or 0) * overlay["vitals"]["hrv_factor"], 1)
            vitals["sleep"] = overlay["vitals"]["sleep"]
            current.update(status=overlay["status"], drift=overlay["drift"], vitals=vitals)
        count = conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE astronaut_id=? AND level='critical' AND acked_at IS NULL",
            (astronaut_id,),
        ).fetchone()[0]
        profile = get_crew_profile_data(astronaut_id)
        result.append({"id": astronaut_id, "name": astronaut["name"], "role": astronaut["role"], **current,
                       "baseline": profile["baseline"] if profile else None, "unacked_critical": count, "attending": service.ledger.attending(astronaut_id)})
    return result

@router.get("/{astronaut_id}")
def get_astronaut(
    astronaut_id: str,
    user=Depends(auth.current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
    service: PlannerService = Depends(get_planner_service),
):
    auth.ensure_can_read_astronaut(user, astronaut_id)
    row = conn.execute("SELECT * FROM astronauts WHERE id=?", (astronaut_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Astronaut not found.")
    try:
        health = get_crew_profile_data(astronaut_id)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if health is None:
        raise HTTPException(status_code=404, detail="No biometric history found for this astronaut.")
    health = dict(health)
    health.setdefault("drift", health.get("drift_score", 0.0))
    overlay = scenario_state.health_overlay(astronaut_id, service.clock)
    if overlay:
        vitals = dict(health["vitals"])
        vitals["hr"] = round((vitals.get("hr") or 0) + overlay["vitals"]["hr"], 1)
        vitals["hrv"] = round((vitals.get("hrv") or 0) * overlay["vitals"]["hrv_factor"], 1)
        vitals["sleep"] = overlay["vitals"]["sleep"]
        health.update(status=overlay["status"], drift=overlay["drift"], vitals=vitals, drivers=overlay["drivers"])
    check = conn.execute(
        "SELECT at, feeling, symptoms, note FROM checkins WHERE astronaut_id=? ORDER BY at DESC, id DESC LIMIT 1",
        (astronaut_id,),
    ).fetchone()
    checkin = None
    if check:
        try:
            symptoms = json.loads(check["symptoms"] or "[]")
        except (TypeError, ValueError):
            symptoms = []
        checkin = {"at": check["at"], "feeling": check["feeling"], "symptoms": symptoms, "note": check["note"]}
    alerts = conn.execute(
        "SELECT id, level, created_at, acked_by, acked_at FROM alerts "
        "WHERE astronaut_id=? ORDER BY created_at DESC, id DESC LIMIT 100",
        (astronaut_id,),
    ).fetchall()
    return {"id": row["id"], "name": row["name"], "role": row["role"], **health,
            "file": {"age": row["age"], "blood": row["blood_type"], "allergies": row["allergies"] or "Not recorded", "notes": row["notes"] or ""},
            "checkin": checkin, "alerts": [dict(a) for a in alerts]}


@router.get("/{astronaut_id}/forecast")
def get_forecast(
    astronaut_id: str,
    user=Depends(auth.current_user),
    service: PlannerService = Depends(get_planner_service),
):
    auth.ensure_can_read_astronaut(user, astronaut_id)
    try:
        current = get_crew_snapshot().get(astronaut_id)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if current is None:
        raise HTTPException(status_code=404, detail="No biometric history found for this astronaut.")
    overlay = scenario_state.health_overlay(astronaut_id, service.clock)
    status = overlay["status"] if overlay else current["status"]
    base = {"nominal": 8, "advisory": 35, "critical": 70}.get(status, 8)
    slope = {"nominal": 0.02, "advisory": 0.25, "critical": 0.5}.get(status, 0.02)
    points = []
    for hours in range(0, 49, 4):
        risk = min(100, base + slope * hours)
        spread = 6 + hours * 0.2
        points.append({"h": hours, "risk": round(risk), "lo": max(0, round(risk - spread)), "hi": min(100, round(risk + spread))})
    peak = points[-1]
    explanation = (
        "Vitals track this astronaut's personal baseline. No upward risk is expected over the next 48 hours."
        if status == "nominal"
        else f"Current {status} status persists in this estimate; risk reaches about {peak['risk']}% within 48 hours."
    )
    return {"points": points, "peak_risk": peak["risk"], "peak_in_hours": 48, "explanation": explanation}


@router.post("/{astronaut_id}/checkin")
def submit_checkin(
    astronaut_id: str,
    body: CheckinBody,
    user=Depends(auth.current_user),
    conn: sqlite3.Connection = Depends(db.get_db),
):
    if user["role"] != "astronaut" or user["astronaut_id"] != astronaut_id:
        raise HTTPException(status_code=403, detail="Only this astronaut can submit their own check-in.")
    if conn.execute("SELECT 1 FROM astronauts WHERE id = ?", (astronaut_id,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Astronaut not found.")
    at = db.now_iso()
    conn.execute(
        "INSERT INTO checkins (astronaut_id, at, feeling, symptoms, note) VALUES (?, ?, ?, ?, ?)",
        (astronaut_id, at, body.feeling, json.dumps(body.symptoms), body.note.strip()),
    )
    conn.commit()
    return {"ok": True, "at": at, "feeling": body.feeling, "symptoms": body.symptoms, "note": body.note.strip()}


@router.patch("/{astronaut_id}/notes")
def update_notes(astronaut_id: str, body: NotesUpdate, user=Depends(auth.require_roles("medical", "admin")), conn: sqlite3.Connection = Depends(db.get_db)):
    row = conn.execute("SELECT id FROM astronauts WHERE id=?", (astronaut_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Astronaut not found.")
    conn.execute("UPDATE astronauts SET notes=? WHERE id=?", (body.notes, astronaut_id))
    conn.commit()
    return {"ok": True, "notes": body.notes}
