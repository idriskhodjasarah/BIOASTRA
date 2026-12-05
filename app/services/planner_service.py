import json
import os
import threading

from app.config import PLANNER_STATE_FILE, ROOT
from app.services import scenario_state
from app.services.countermeasures import (
    DEFAULT_CATALOG, DEFAULT_STOCK, CabinContext, Inventory, TaskLedger, lighting_for, load_catalog_and_stock,
    matching_protocols, minimum_status_ok, plan_for_crew,
)
from app.services.simclock import SimClock

COUNTERMEASURES_JSON = ROOT / "data" / "raw" / "countermeasures_inventory_and_links.json"


class PlannerService:
    """What the API talks to: the clock, the inventory, the task ledger and the latest cabin reading.

    `detector` is the DetectorService (needs latest_status_of_everyone() and history_of()).
    Every change to stock or tasks is saved to `state_file`, so an API restart does not forget what was sent or used.
    """

    def __init__(self, detector, clock: SimClock | None = None, state_file=PLANNER_STATE_FILE):
        self.detector = detector
        self.clock = clock or SimClock()
        self.state_file = state_file
        if COUNTERMEASURES_JSON.exists():
            self.catalog, stock = load_catalog_and_stock(COUNTERMEASURES_JSON)
        else:
            self.catalog, stock = DEFAULT_CATALOG, DEFAULT_STOCK
        self.inventory = Inventory(stock)
        self.ledger = TaskLedger(self.catalog, self.inventory)
        self.cabin = CabinContext()
        self.lock = self.inventory.lock
        self._load()

    # ------------------------------------------------------------------ saved state
    def _save(self) -> None:
        if not self.state_file:
            return
        data = {"inventory": self.inventory.to_dict(), "ledger": self.ledger.to_dict()}
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self.state_file)               # never leaves a half-written file

    def _load(self) -> None:
        if not self.state_file or not self.state_file.exists():
            return
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            self.inventory.load(data["inventory"])
            self.ledger.load(data["ledger"])
        except (ValueError, KeyError, TypeError):      # corrupt file: start clean rather than crash the API
            self.inventory.reset()
            self.ledger.reset()

    # ------------------------------------------------------------------ cabin
    def set_cabin(self, radiation_usv_h: float, lighting_mode: str | None = None) -> CabinContext:
        self.cabin = CabinContext(radiation_usv_h, lighting_mode)
        return self.cabin

    # ------------------------------------------------------------------ plan
    def _pattern_z(self, crew_id: str) -> dict[str, float]:
        """Latest non-empty z-scores: the 15:00 gap rows have none, so look a little further back."""
        for status in reversed(self.detector.history_of(crew_id, 24) or []):
            if status.metric_z_scores:
                return status.metric_z_scores
        return {}

    def _context(self):
        statuses = self.detector.latest_status_of_everyone()
        patterns = {status.crew_id: self._pattern_z(status.crew_id) for status in statuses}
        run = scenario_state.active_run(self.clock)
        if run is not None and run["done"] >= 2:
            selected_ids = set(run.get("astronaut_ids", [run["astronaut_id"]]))
            for index, status in enumerate(statuses):
                if status.crew_id not in selected_ids:
                    continue
                overlay = scenario_state.health_overlay(status.crew_id, self.clock)
                if overlay is None:
                    continue
                statuses[index] = status.model_copy(update={"status": "Critical", "drift_score": overlay["drift"]})
                patterns[status.crew_id] = {"sleep_hours_last_24h": 2.0}
        moment = self.clock.now()
        cabin = CabinContext(self.cabin.radiation_usv_h, self.cabin.lighting_mode or lighting_for(moment))
        return statuses, patterns, cabin, moment

    def plan(self) -> dict:
        with self.lock:
            statuses, patterns, cabin, moment = self._context()
            return plan_for_crew(statuses, patterns, cabin, self.catalog, self.inventory, self.ledger, moment)

    def plan_for(self, crew_id: str) -> dict | None:
        return self.plan()["crew"].get(crew_id)

    def recommendations_for(self, crew_id: str) -> list[dict] | None:
        """The flat list the frontend card list reads (GET /crew/{id}/countermeasures)."""
        entry = self.plan_for(crew_id)
        return None if entry is None else entry["recommendations"]

    def sync_automatic_recommendations(self, crew_id: str) -> None:
        """Turn available app suggestions into astronaut tasks once, reserving supplies as tasks do."""
        with self.lock:
            entry = self.plan_for(crew_id)
            if entry is None:
                return
            created = False
            for recommendation in entry["recommendations"]:
                if not recommendation["available"]:
                    continue
                self.ledger.send(
                    crew_id,
                    recommendation["protocol"],
                    self.clock.now(),
                    assigned_by="System",
                    why=recommendation["fits_reason"],
                    is_recommendation=True,
                )
                created = True
            if created:
                self._save()

    # ------------------------------------------------------------------ actions
    def send(self, crew_id: str, protocol: str, assigned_by: str = "Medical team", note: str = "") -> dict:
        """Send a protocol as a task. Refused when the astronaut's status/pattern does not match it, when it is already
        waiting, or when the supplies are not free. The repeat wait only hides the suggestion: a surgeon may still send
        a protocol that was done recently."""
        with self.lock:
            if protocol not in self.catalog:
                raise KeyError(f"Unknown protocol {protocol}.")
            statuses, patterns, cabin, moment = self._context()
            status = next((s for s in statuses if s.crew_id == crew_id), None)
            if status is None:
                raise KeyError(f"No readings received yet for {crew_id}.")
            matches = matching_protocols(status, patterns.get(crew_id, {}), cabin, moment)
            if protocol not in matches or not minimum_status_ok(protocol, status.status):
                raise ValueError("That protocol does not fit this astronaut's current status.")
            task = self.ledger.send(crew_id, protocol, moment, assigned_by, note, why=matches[protocol])
            self._save()
            return task.as_api()

    def send_custom(self, crew_id: str, title: str, text: str, supplies: list[dict], assigned_by: str = "Medical team") -> dict:
        with self.lock:
            if self.recommendations_for(crew_id) is None:
                raise KeyError(f"No readings received yet for {crew_id}.")
            task = self.ledger.send_custom(crew_id, title, text, supplies, self.clock.now(), assigned_by)
            self._save()
            return task.as_api()

    def complete(self, task_id: str, used=None) -> dict:
        with self.lock:
            task, removed = self.ledger.complete(task_id, self.clock.now(), used)
            self._save()
            return {"task_id": task.id, "status": task.status, "removed": removed, "inventory": self.inventory.snapshot()}

    def mark_not_done(self, task_id: str) -> dict:
        with self.lock:
            task = self.ledger.mark_not_done(task_id, self.clock.now())
            self._save()
            return {"task_id": task.id, "status": task.status, "not_done_at": task.not_done_at.isoformat()}

    def log_use(self, crew_id: str, used) -> dict:
        with self.lock:
            removed = self.ledger.log_use(crew_id, used, self.clock.now())
            self._save()
            return {"removed": removed, "inventory": self.inventory.snapshot()}

    def cancel(self, task_id: str) -> dict:
        with self.lock:
            task = self.ledger.cancel(task_id)
            self._save()
            return {"task_id": task.id, "status": task.status}

    def reset(self) -> None:
        with self.lock:
            self.inventory.reset()
            self.ledger.reset()
            self.cabin = CabinContext()
            self._save()


_service: PlannerService | None = None
_service_lock = threading.Lock()


def get_planner_service() -> PlannerService:
    global _service
    with _service_lock:
        if _service is None:
            from app.services.detector_service import get_detector_service
            _service = PlannerService(get_detector_service())
        return _service
