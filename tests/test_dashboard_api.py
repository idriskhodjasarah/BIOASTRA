# tests/test_dashboard_api.py
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import auth, config, db
from app.main import app
from app.services import cabin_service


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "dashboard-api.db")
    db.init_db()
    app.dependency_overrides[auth.current_user] = lambda: {"username": "surgeon1", "name": "Flight Surgeon 1", "role": "medical", "astronaut_id": None}
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_mission_day_is_read_from_the_data(client):
    last = pd.read_csv(config.CLEAN / "cabin_clean.csv")["mission_day"].max()
    assert client.get("/api/mission").json() == {"day": int(last // 1) + 1}


def test_cabin_matches_the_contract_and_the_last_reading(client):
    body = client.get("/api/cabin").json()
    frame = pd.read_csv(config.CLEAN / "cabin_clean.csv").sort_values("mission_day")
    last = frame.iloc[-1]
    assert set(body) == {"now", "ranges", "series"}
    assert body["now"]["co2_ppm"] == int(last["co2_ppm"])
    assert body["now"]["lighting"] == last["lighting_mode"]
    assert set(body["ranges"]) == {"pressure_kpa", "co2_ppm", "temp_c", "radiation_usv_hr"}
    assert all(lo < hi for lo, hi in body["ranges"].values())
    assert [p["h"] for p in body["series"]] == list(range(-23, 1))
    assert set(body["series"][0]) == {"h", "pressure_kpa", "co2_ppm", "temp_c", "radiation_usv_hr"}


def test_normal_range_ignores_radiation_events(client):
    body = client.get("/api/cabin").json()
    assert body["ranges"]["radiation_usv_hr"][1] < 40   # storms in the data are 99-107 uSv/h


def test_requires_login():
    app.dependency_overrides.clear()
    assert TestClient(app).get("/api/cabin").status_code == 401


def test_missing_file_is_a_readable_503(client, monkeypatch, tmp_path):
    monkeypatch.setattr(cabin_service, "CABIN_FILE", tmp_path / "nope.csv")
    cabin_service.clear_cache()
    try:
        r = client.get("/api/cabin")
        assert r.status_code == 503 and "clean_data.py" in r.json()["detail"]
    finally:
        monkeypatch.undo(); cabin_service.clear_cache()


def test_crew_rows_carry_baseline_for_the_cards(client):
    rows = client.get("/api/crew").json()
    assert rows and all(isinstance(r["baseline"]["hr"], list) and len(r["baseline"]["hr"]) == 2 for r in rows)
