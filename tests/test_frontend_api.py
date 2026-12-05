import pytest
from datetime import timedelta
from fastapi.testclient import TestClient

from app import auth, config, db
from app.main import app
from app.routes import scenario as scenario_routes
from app.services import scenario_state
from app.services.detector_service import DetectorService
from app.services.planner_service import PlannerService, get_planner_service
from app.services.simclock import SimClock
from tests.test_countermeasures import status


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "frontend-api.db")
    monkeypatch.setattr(config, "PASSWORD_HASH_ITERATIONS", 1000)
    db.init_db()
    detector = DetectorService()
    detector.history["AST-02"].append(status())
    service = PlannerService(detector, SimClock("2026-11-27T10:00:00Z"), state_file=None)
    current_user = {"username": "admin", "name": "Test Admin", "role": "admin", "astronaut_id": None}
    app.dependency_overrides[auth.current_user] = lambda: current_user
    app.dependency_overrides[get_planner_service] = lambda: service
    scenario_state.reset()
    with TestClient(app) as test_client:
        yield test_client, current_user, service
    scenario_state.reset()
    app.dependency_overrides.clear()


def test_profile_forecast_and_chart_contract(client):
    test_client, _, _ = client
    recommendations = test_client.get("/api/crew/AST-02/countermeasures")
    assert recommendations.status_code == 200
    assert isinstance(recommendations.json(), list)
    profile = test_client.get("/api/crew/AST-02").json()
    assert isinstance(profile["drift"], (int, float))
    assert isinstance(profile["baseline"]["hrv"], list)
    assert len(profile["baseline"]["hrv"]) == 2
    assert profile["series"][0]["h"] >= -71
    assert profile["series"][-1]["h"] == 48
    measured = next(point for point in reversed(profile["series"]) if point.get("h") == 0)
    projected = profile["series"][-1]
    assert {"h", "hrv", "hrv_band", "hrv_f"}.issubset(measured)
    assert {"h", "hrv_band", "hrv_f"}.issubset(projected)
    forecast = test_client.get("/api/crew/AST-02/forecast")
    assert forecast.status_code == 200
    assert set(forecast.json()) == {"points", "peak_risk", "peak_in_hours", "explanation"}
    assert forecast.json()["points"][-1]["h"] == 48


def test_custom_task_inventory_and_completion_share_one_service(client):
    test_client, user, service = client
    response = test_client.post(
        "/api/crew/AST-02/recommendations",
        json={"title": "Hydrate", "text": "Drink one electrolyte pack.", "supplies": [{"item": "electrolyte_packs", "needed": 1}]},
    )
    assert response.status_code == 200
    task_id = response.json()["id"]
    task_list = test_client.get("/api/crew/AST-02/tasks").json()
    assert task_list[0]["id"] == task_id
    assert test_client.get("/api/inventory").json() == service.inventory.snapshot()

    user.update(username="ast02", name="Astronaut AST-02", role="astronaut", astronaut_id="AST-02")
    completed = test_client.post(f"/api/tasks/{task_id}/complete", json={"used": [{"item": "electrolyte_packs", "qty": 1}]})
    assert completed.status_code == 200
    assert completed.json()["status"] == "done"
    assert test_client.get("/api/supplies/usage").json()[0]["name"] != "AST-02"
    assert test_client.post(f"/api/tasks/{task_id}/complete", json={"used": []}).status_code == 409


def test_checkin_is_self_only_and_alert_ack_updates_profile(client):
    test_client, user, _ = client
    conn = db.connect()
    try:
        cursor = conn.execute(
            "INSERT INTO alerts (astronaut_id, level, created_at) VALUES (?, ?, ?)",
            ("AST-02", "critical", db.now_iso()),
        )
        alert_id = cursor.lastrowid
        conn.commit()
    finally:
        conn.close()

    ack = test_client.post(f"/api/alerts/{alert_id}/ack")
    assert ack.status_code == 200
    assert ack.json()["acked_by"] == "Test Admin"

    user.update(username="ast02", name="Astronaut AST-02", role="astronaut", astronaut_id="AST-02")
    checkin = test_client.post(
        "/api/crew/AST-02/checkin",
        json={"feeling": "okay", "symptoms": ["tired"], "note": "After exercise"},
    )
    assert checkin.status_code == 200
    assert test_client.get("/api/crew/AST-02").json()["checkin"]["symptoms"] == ["tired"]
    assert test_client.post("/api/crew/AST-03/checkin", json={"feeling": "okay"}).status_code == 403
    assert test_client.post(f"/api/alerts/{alert_id}/ack").status_code == 403


def test_scenario_routes_match_frontend_and_are_admin_only(client):
    test_client, user, _ = client
    assert test_client.post("/api/scenario/time-scale", json={"factor": 600}).status_code == 200
    injected = test_client.post(
        "/api/scenario/inject",
        json={"astronaut_id": "AST-04", "pattern": "hr_up_hrv_down_sleep_loss", "during_blackout": True},
    )
    assert injected.status_code == 200
    assert test_client.get("/api/scenario").json()["steps"][0]["label"] == "Drift detected"
    assert test_client.get("/api/comms/link").json()["state"] == "blackout"

    user.update(username="ast04", name="Astronaut AST-04", role="astronaut", astronaut_id="AST-04")
    assert test_client.get("/api/scenario").status_code == 403
    assert test_client.post("/api/scenario/reset").status_code == 403


def test_dataset_simulation_targets_every_crew_member(client, monkeypatch):
    test_client, user, service = client
    monkeypatch.setattr(scenario_routes, "get_active_dataset_info", lambda: {"crew_ids": ["AST-02", "AST-04"]})
    injected = test_client.post("/api/scenario/inject", json={"scope": "dataset", "during_blackout": False})
    assert injected.status_code == 200
    assert injected.json()["crew_count"] == 2

    service.clock.jump_to(service.clock.now() + timedelta(seconds=12))
    scenario = test_client.get("/api/scenario").json()
    assert scenario["scope"] == "dataset"
    assert scenario["astronaut_ids"] == ["AST-02", "AST-04"]
    assert scenario["crew_count"] == 2
    statuses = {member["id"]: member["status"] for member in test_client.get("/api/crew").json()}
    assert statuses["AST-02"] == "critical"
    assert statuses["AST-04"] == "critical"
    overlay_two = test_client.get("/api/crew/AST-02").json()
    overlay_four = test_client.get("/api/crew/AST-04").json()
    assert overlay_two["drift"] != overlay_four["drift"]
    assert overlay_two["drift"] == test_client.get("/api/crew/AST-02").json()["drift"]

    user.update(username="ast02", name="Astronaut AST-02", role="astronaut", astronaut_id="AST-02")
    tasks = test_client.get("/api/crew/AST-02/tasks").json()
    recommendation = next(task for task in tasks if task["is_recommendation"])
    inventory_before = service.inventory.snapshot()
    not_done = test_client.post(f"/api/tasks/{recommendation['id']}/not-done", json={})
    assert not_done.status_code == 200
    assert not_done.json()["status"] == "not_done"
    assert service.inventory.snapshot() == inventory_before
