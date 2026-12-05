"""SQLite-backed packet state and destination deduplication for the DTN simulator."""
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from app.services.dtn.packet import Packet


class PacketStore:
    """Persist queued packet state and remember packets already delivered.

    A destination delivery record is independent of the sender's ACK state:
    losing an ACK must not cause the destination to process the packet twice.
    """

    def __init__(self, path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS packets (
                    packet_id TEXT PRIMARY KEY,
                    packet_json TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value REAL NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS deliveries (
                    packet_id TEXT PRIMARY KEY,
                    delivered_at REAL NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS scheduler_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path)
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def save_packet(self, packet):
        payload = json.dumps(asdict(packet))
        with self._db() as db:
            db.execute(
                "INSERT INTO packets(packet_id, packet_json) VALUES(?, ?) "
                "ON CONFLICT(packet_id) DO UPDATE SET packet_json=excluded.packet_json",
                (packet.packet_id, payload),
            )

    def get_packet(self, packet_id):
        with self._db() as db:
            row = db.execute(
                "SELECT packet_json FROM packets WHERE packet_id = ?",
                (packet_id,),
            ).fetchone()
        return Packet(**json.loads(row[0])) if row else None

    def record_delivery(self, packet_id, delivered_at):
        """Return True only for the first delivery of this packet ID."""
        with self._db() as db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO deliveries(packet_id, delivered_at) VALUES(?, ?)",
                (packet_id, float(delivered_at)),
            )
            return cursor.rowcount == 1

    def was_delivered(self, packet_id):
        with self._db() as db:
            row = db.execute(
                "SELECT 1 FROM deliveries WHERE packet_id = ?", (packet_id,)
            ).fetchone()
        return row is not None

    def pending_bytes(self):
        with self._db() as db:
            rows = db.execute("SELECT packet_json FROM packets").fetchall()
        total = 0
        for (payload,) in rows:
            packet = json.loads(payload)
            if packet["status"] == "QUEUED" and not packet.get("retention_expired", False):
                total += int(packet["payload_bytes"])
        return total

    def get_simulation_time(self):
        with self._db() as db:
            row = db.execute(
                "SELECT value FROM metadata WHERE key = ?", ("simulation_time",)
            ).fetchone()
        return float(row[0]) if row else None

    def save_simulation_time(self, current_time):
        with self._db() as db:
            db.execute(
                "INSERT INTO metadata(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("simulation_time", float(current_time)),
            )

    def get_scheduler_state(self):
        """Restore in-flight transmission and pending ACK/timeout events."""
        with self._db() as db:
            row = db.execute(
                "SELECT value FROM scheduler_state WHERE key = ?",
                ("state",),
            ).fetchone()
        return json.loads(row[0]) if row else {
            "link_busy_until": 0.0,
            "pending_events": [],
        }

    def save_scheduler_state(self, state):
        payload = json.dumps(state)
        with self._db() as db:
            db.execute(
                "INSERT INTO scheduler_state(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("state", payload),
            )

    def close(self):
        """Compatibility hook; connections are short-lived and already closed."""
        return None
