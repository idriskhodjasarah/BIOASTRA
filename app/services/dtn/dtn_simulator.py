from pathlib import Path

from app.services.dtn.packet_loader import PacketLoader
from app.services.dtn.priority_queue import PriorityQueue
from app.services.dtn.contact_manager import ContactManager
from app.services.dtn.transmission_manager import TransmissionManager
from app.services.dtn.blackout_manager import BlackoutManager
from app.services.dtn.noaa_swpc_provider import NoaaSwpcProvider
from app.services.dtn.packet_store import PacketStore


class DTNSimulator:
    """Single-hop store-and-forward simulator using QUEUED/ACKNOWLEDGED only."""

    def __init__(
        self, csv_path, config, contact_windows, time_step=1.0,
        ack_policy=None, blackout_manager=None, blackout_intervals=None,
        blackout_provider=None, link_context=None, packet_store=None,
        storage_path=None
    ):
        self.csv_path = Path(csv_path)
        self.config = config
        self.time_step = float(time_step)
        if self.time_step <= 0:
            raise ValueError("time_step must be positive")

        self.packet_loader = PacketLoader(self.csv_path)
        self.priority_queue = PriorityQueue()
        self.contact_manager = ContactManager(contact_windows)
        self.transmission_manager = TransmissionManager(config, self.contact_manager)
        self.ack_policy = ack_policy or (lambda packet, attempt_number: True)
        if blackout_provider is None and config.enable_noaa_blackouts:
            blackout_provider = NoaaSwpcProvider(
                cache_seconds=config.noaa_cache_seconds
            )
        self.blackout_manager = blackout_manager or BlackoutManager(
            scheduled_intervals=blackout_intervals,
            external_provider=blackout_provider,
            minimum_external_severity=config.noaa_minimum_severity,
        )
        self.link_context = link_context
        # Durable by default; tests can isolate state with a temporary CSV path
        # or inject an in-memory-compatible PacketStore implementation.
        self.packet_store = packet_store or PacketStore(
            storage_path or self.csv_path.with_suffix(".dtn.sqlite3")
        )

        self.current_time = 0.0
        self.all_packets = []
        self.selected_packets = []
        self.active_packets = {}
        self.retry_not_before = {}
        self.expired_packets = []
        self.simulation_events = []
        self._capacity_blocked_ids = set()
        self._new_packet_ids = set()
        self.link_busy_until = 0.0
        self.pending_events = []
        self.pending_ack_packet_ids = set()

    def load_and_select_packets(self):
        self.all_packets = self.packet_loader.load_packets()
        selected = []
        for source_packet in self.all_packets:
            if source_packet.historical_status != "QUEUED":
                continue
            # Restore persisted sender state after a process restart.
            packet = self.packet_store.get_packet(source_packet.packet_id)
            if packet is None:
                # Bundle lifetime starts at creation, not storage admission.
                source_packet.reset_for_replay()
                source_packet.initialize_ttl(self.config.packet_ttl_seconds)
                self._new_packet_ids.add(source_packet.packet_id)
                selected.append(source_packet)
            else:
                selected.append(packet)
        priority_rank = {"CRITICAL": 0, "ADVISORY": 1, "ROUTINE": 2}
        self.selected_packets = sorted(
            selected, key=lambda packet: (packet.t_s, priority_rank[packet.priority])
        )
        self.retry_not_before = {
            packet.packet_id: packet.retry_not_before
            for packet in self.selected_packets if packet.retry_not_before > 0
        }
        scheduler_state = self.packet_store.get_scheduler_state()
        self.link_busy_until = float(scheduler_state.get("link_busy_until", 0.0))
        self.pending_events = list(scheduler_state.get("pending_events", []))
        self.pending_ack_packet_ids = {
            event["packet_id"] for event in self.pending_events
        }
        return self.selected_packets

    def admit_arriving_packets(self):
        for index, packet in enumerate(self.selected_packets):
            if packet.packet_id in self.active_packets:
                continue
            if packet.status == "ACKNOWLEDGED" or packet.retention_expired:
                continue
            if packet.t_s > self.current_time:
                continue

            already_stored = self.packet_store.get_packet(packet.packet_id)
            if already_stored is None:
                used = self.packet_store.pending_bytes()
                reserved_for_critical = 0
                if packet.priority != "CRITICAL":
                    reserved_for_critical = sum(
                        candidate.payload_bytes
                        for candidate in self.selected_packets
                        if candidate.priority == "CRITICAL"
                        and candidate.packet_id not in self.active_packets
                        and candidate.status == "QUEUED"
                        and not candidate.retention_expired
                        and self.packet_store.get_packet(candidate.packet_id) is None
                    )
                    reserved_for_critical = min(
                        reserved_for_critical, self.config.storage_capacity_bytes
                    )
                if used + packet.payload_bytes + reserved_for_critical > self.config.storage_capacity_bytes:
                    if packet.packet_id not in self._capacity_blocked_ids:
                        self.simulation_events.append({
                            "time": self.current_time,
                            "event": "STORAGE_CAPACITY_BLOCKED",
                            "packet_id": packet.packet_id,
                            "used_bytes": used,
                            "capacity_bytes": self.config.storage_capacity_bytes,
                        })
                        self._capacity_blocked_ids.add(packet.packet_id)
                    continue
                # TTL was initialized at packet creation during loading.
                self.packet_store.save_packet(packet)
            else:
                packet = already_stored
                self.selected_packets[index] = packet

            self.active_packets[packet.packet_id] = packet
            self.simulation_events.append({
                "time": self.current_time,
                "event": "PACKET_STORED",
                "packet_id": packet.packet_id,
            })
            if packet.retention_expired:
                self.expired_packets.append(packet)
            else:
                self.priority_queue.add_packet(packet)

    def advance_time(self, new_time):
        elapsed = new_time - self.current_time
        if elapsed < 0:
            raise ValueError("Simulation time cannot move backwards")
        if elapsed == 0:
            return
        for packet in self.selected_packets:
            # A packet created during this interval only ages after t_s.
            packet_elapsed = max(
                0.0, new_time - max(self.current_time, packet.t_s)
            )
            if (packet.status == "QUEUED"
                    and not packet.retention_expired
                    and packet.decrease_ttl(packet_elapsed)):
                self.expired_packets.append(packet)
                self.retry_not_before.pop(packet.packet_id, None)
                packet.retry_not_before = 0.0
                self.simulation_events.append({
                    "time": new_time,
                    "event": "RETENTION_EXPIRED",
                    "packet_id": packet.packet_id,
                })
            if (packet.packet_id in self.active_packets
                    or packet.packet_id not in self._new_packet_ids):
                self.packet_store.save_packet(packet)
        self.current_time = new_time
        self.packet_store.save_simulation_time(self.current_time)

    def _next_queued_packet(self):
        deferred = []
        selected = None
        while not self.priority_queue.is_empty():
            packet = self.priority_queue.get_next_packet()
            if packet.status != "QUEUED" or packet.retention_expired:
                continue
            if packet.packet_id in self.pending_ack_packet_ids:
                continue
            if self.retry_not_before.get(packet.packet_id, 0.0) > self.current_time:
                deferred.append(packet)
                continue
            selected = packet
            break
        for packet in deferred:
            self.priority_queue.add_packet(packet)
        return selected

    def _next_event_time(self, simulation_end):
        candidates = [
            packet.t_s for packet in self.selected_packets
            if packet.packet_id not in self.active_packets and packet.t_s > self.current_time
        ]
        blackout_change = self.blackout_manager.next_scheduled_change_after(self.current_time)
        if blackout_change is not None:
            candidates.append(blackout_change)
        for start, end in self.contact_manager.contact_windows:
            if start > self.current_time:
                candidates.append(start)
            if end > self.current_time and end != float("inf"):
                candidates.append(end)
        candidates.extend(
            retry_time for retry_time in self.retry_not_before.values()
            if retry_time > self.current_time
        )
        if self.link_busy_until > self.current_time:
            candidates.append(self.link_busy_until)
        candidates.extend(
            event["time"] for event in self.pending_events
            if event["time"] > self.current_time
        )
        candidates.extend(
            max(self.current_time, packet.t_s) + packet.ttl_remaining
            for packet in self.selected_packets
            if packet.status == "QUEUED" and not packet.retention_expired
            and packet.ttl_remaining is not None and packet.ttl_remaining > 0
        )
        candidates = [value for value in candidates if self.current_time < value <= simulation_end]
        return min(candidates) if candidates else simulation_end

    def _save_scheduler_state(self):
        self.packet_store.save_scheduler_state({
            "link_busy_until": self.link_busy_until,
            "pending_events": self.pending_events,
        })

    def _process_pending_events(self):
        due = [event for event in self.pending_events if event["time"] <= self.current_time]
        self.pending_events = [
            event for event in self.pending_events if event["time"] > self.current_time
        ]
        for event in sorted(due, key=lambda item: (item["time"], item["type"])):
            packet = self.active_packets.get(event["packet_id"])
            self.pending_ack_packet_ids.discard(event["packet_id"])
            if packet is None or packet.status != "QUEUED":
                continue
            if event["type"] == "ACK":
                self.transmission_manager.record_acknowledgement(packet)
                self.retry_not_before.pop(packet.packet_id, None)
                packet.retry_not_before = 0.0
                self.packet_store.save_packet(packet)
                self.simulation_events.append({
                    "time": event["time"],
                    "event": "FINAL_ACK_RECEIVED",
                    "packet_id": packet.packet_id,
                })
                continue

            packet.retransmit_count += 1
            self.simulation_events.append({
                "time": event["time"],
                "event": "ACK_TIMEOUT",
                "packet_id": packet.packet_id,
                "retransmit_count": packet.retransmit_count,
            })
            # Every timeout makes this packet eligible for another attempt.
            # TTL, not an attempt limit, determines whether a non-critical
            # packet remains eligible. Critical packets have no automatic TTL.
            if not packet.retention_expired:
                self.retry_not_before.pop(packet.packet_id, None)
                packet.retry_not_before = 0.0
                self.priority_queue.add_packet(packet)
            self.packet_store.save_packet(packet)

        self._save_scheduler_state()

    def _attempt_transmission(self, packet):
        duration = self.transmission_manager.transmission_duration(packet)

        # Every attempt must fit entirely outside scheduled or applicable
        # external blackouts, including the first transmission.
        if not self.blackout_manager.can_transmit(
            self.current_time, duration, self.link_context
        ):
            retry_time = self.blackout_manager.next_retry_time(
                self.current_time,
                duration,
                poll_interval=max(
                    self.time_step, float(self.config.noaa_cache_seconds or 0)
                ),
            )
            self.retry_not_before[packet.packet_id] = retry_time
            packet.retry_not_before = retry_time
            self.priority_queue.add_packet(packet)
            self.simulation_events.append({
                "time": self.current_time,
                "event": "BLACKOUT_RETRY_DEFERRED",
                "packet_id": packet.packet_id,
                "retry_at": retry_time,
            })
            self.packet_store.save_packet(packet)
            return False

        attempt_number = packet.retransmit_count + 1
        ack_received = bool(self.ack_policy(packet, attempt_number))
        result = self.transmission_manager.transmit_packet(
            packet, self.current_time, ack_received=ack_received
        )
        if result["status"] == "BLOCKED":
            self.priority_queue.add_packet(packet)
            return False

        transmission_end = self.current_time + result["transmission_time"]
        self.link_busy_until = transmission_end
        self.simulation_events.append({
            "time": self.current_time,
            "event": "TRANSMISSION_ATTEMPT",
            "packet_id": packet.packet_id,
            "attempt": attempt_number,
        })

        destination_arrival = transmission_end + self.config.latency_seconds
        first_delivery = self.packet_store.record_delivery(
            packet.packet_id, destination_arrival
        )
        self.simulation_events.append({
            "time": destination_arrival,
            "event": "DESTINATION_DELIVERED" if first_delivery else "DUPLICATE_SUPPRESSED",
            "packet_id": packet.packet_id,
        })
        # The destination acknowledges every received copy. A duplicate is
        # not processed again, but its ACK is sent again so the sender can
        # recover when an earlier ACK was lost on the return path.
        self.simulation_events.append({
            "time": destination_arrival,
            "event": "DESTINATION_ACK_SENT" if first_delivery else "DUPLICATE_ACK_RESENT",
            "packet_id": packet.packet_id,
            "attempt": attempt_number,
        })

        event_type = "ACK" if ack_received else "TIMEOUT"
        event_time = result["ack_time"] if ack_received else result["timeout_time"]
        self.pending_events.append({
            "time": event_time,
            "type": event_type,
            "packet_id": packet.packet_id,
            "attempt": attempt_number,
        })
        self.pending_ack_packet_ids.add(packet.packet_id)
        self.pending_events.sort(key=lambda item: item["time"])
        self._save_scheduler_state()
        return True

    def run(self):
        self.load_and_select_packets()
        if not self.selected_packets:
            return self.get_results()

        first_arrival = min(packet.t_s for packet in self.selected_packets)
        saved_time = self.packet_store.get_simulation_time()
        self.current_time = max(first_arrival, saved_time or first_arrival)
        # Account for age since creation before the first simulation step,
        # including packets not yet admitted because storage is full.
        for packet in self.selected_packets:
            if packet.packet_id in self._new_packet_ids:
                age = max(0.0, self.current_time - packet.t_s)
                if packet.decrease_ttl(age):
                    self.expired_packets.append(packet)
                    self.simulation_events.append({
                        "time": self.current_time,
                        "event": "RETENTION_EXPIRED",
                        "packet_id": packet.packet_id,
                    })
        last_arrival = max(packet.t_s for packet in self.selected_packets)
        finite_contact_ends = [
            end for _, end in self.contact_manager.contact_windows
            if end != float("inf")
        ]
        finite_blackout_ends = [
            end for _, end in self.blackout_manager.scheduled_intervals
            if end != float("inf")
        ]
        retry_horizon = max(self.retry_not_before.values(), default=self.current_time)
        pending_horizon = max(
            (event["time"] for event in self.pending_events),
            default=self.current_time,
        )
        max_packet_duration = max(
            (self.transmission_manager.transmission_duration(packet)
             for packet in self.selected_packets),
            default=0.0,
        )
        pending_recovery_horizon = (
            max(pending_horizon, last_arrival)
            + self.config.ack_timeout_seconds
            + (2 * self.config.latency_seconds) + max_packet_duration
        )
        blackout_recovery_horizon = (
            max(finite_blackout_ends, default=last_arrival)
            + self.config.ack_timeout_seconds
            + (2 * self.config.latency_seconds)
            + max_packet_duration
        )
        simulation_end = max(
            last_arrival + self.config.packet_ttl_seconds,
            self.current_time + self.config.packet_ttl_seconds,
            retry_horizon + self.config.packet_ttl_seconds,
            pending_recovery_horizon,
            blackout_recovery_horizon,
            max(finite_contact_ends, default=last_arrival),
            max(finite_blackout_ends, default=last_arrival),
        )

        while self.current_time <= simulation_end:
            self._process_pending_events()
            self.admit_arriving_packets()

            packet = None
            link_is_free = self.current_time >= self.link_busy_until
            if (link_is_free
                    and self.contact_manager.is_contact_available(self.current_time)):
                packet = self._next_queued_packet()
            if packet is not None:
                if self._attempt_transmission(packet):
                    continue

            all_resolved = all(
                p.status == "ACKNOWLEDGED" or p.retention_expired
                for p in self.selected_packets
            )
            if all_resolved and not self.pending_events:
                break

            next_time = self._next_event_time(simulation_end)
            if next_time <= self.current_time:
                break
            self.advance_time(next_time)

        return self.get_results()

    def get_results(self):
        total = len(self.selected_packets)
        acknowledged = sum(p.status == "ACKNOWLEDGED" for p in self.selected_packets)
        expired = sum(p.retention_expired for p in self.selected_packets)
        return {
            "total_selected": total,
            "acknowledged": acknowledged,
            "failed": 0,
            "expired": expired,
            "still_queued": sum(
                p.status == "QUEUED" and not p.retention_expired
                for p in self.selected_packets
            ),
            "transmission_attempts": len(self.transmission_manager.transmitted_packets),
            "simulation_end_time": self.current_time,
            "storage_used_bytes": self.packet_store.pending_bytes(),
            "storage_capacity_bytes": self.config.storage_capacity_bytes,
        }


def print_results(results):
    print("\n====================================")
    print(" BIOASTRA - DTN SIMULATION RESULTS")
    print("====================================")
    print(f"Selected packets:       {results['total_selected']}")
    print(f"Acknowledged packets:   {results['acknowledged']}")
    print(f"Expired packets:        {results['expired']}")
    print(f"Still queued:           {results['still_queued']}")
    print(f"Transmission attempts:  {results['transmission_attempts']}")
    print(f"Storage used:           {results['storage_used_bytes']} bytes")
    print(f"Simulation end time:    {results['simulation_end_time']:.2f} s")


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parents[3]
    csv_path = project_root / "data" / "clean" / "packets_clean.csv"
    from app.services.dtn.network_config import NetworkConfig

    simulator = DTNSimulator(
        csv_path=csv_path,
        config=NetworkConfig(),
        contact_windows=[(0, float("inf"))],
    )
    print_results(simulator.run())
