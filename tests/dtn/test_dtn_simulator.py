import pandas as pd

from app.services.dtn.dtn_simulator import DTNSimulator
from app.services.dtn.network_config import NetworkConfig


def write_packets(path, rows):
    pd.DataFrame(rows).to_csv(path, index=False)


def packet(packet_id, priority, t_s=0):
    return {
        "packet_id": packet_id,
        "crew_id": "CREW-1",
        "priority": priority,
        "payload_bytes": 100,
        "status": "QUEUED",
        "retransmit_count": 0,
        "created_ts": "2026-12-05T00:00:00Z",
        "t_s": t_s,
    }


def test_critical_packet_does_not_expire_without_contact(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("critical-1", "CRITICAL")])
    simulator = DTNSimulator(
        csv_path, NetworkConfig(packet_ttl_seconds=10),
        contact_windows=[],
    )

    result = simulator.run()
    critical = simulator.selected_packets[0]

    assert result["still_queued"] == 1
    assert result["expired"] == 0
    assert critical.status == "QUEUED"
    assert critical.ttl_remaining is None
    assert critical.retention_expired is False


def test_noncritical_packet_expires_while_waiting_for_contact(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("routine-1", "ROUTINE")])
    simulator = DTNSimulator(
        csv_path, NetworkConfig(packet_ttl_seconds=10),
        contact_windows=[],
    )

    result = simulator.run()
    routine = simulator.selected_packets[0]

    assert result["expired"] == 1
    assert result["still_queued"] == 0
    assert routine.status == "QUEUED"
    assert routine.retention_expired is True


def test_noncritical_retry_stops_when_ttl_expires(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("ttl-retry", "ROUTINE")])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(packet_ttl_seconds=1.1, ack_timeout_seconds=1),
        contact_windows=[(0, float("inf"))],
        ack_policy=lambda packet_obj, attempt: False,
    )

    result = simulator.run()
    attempts = [
        event for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]

    assert len(attempts) == 2
    assert result["expired"] == 1
    assert simulator.selected_packets[0].retention_expired is True


def test_priority_queue_sends_critical_before_routine(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("routine-1", "ROUTINE"),
        packet("critical-1", "CRITICAL"),
    ])
    simulator = DTNSimulator(
        csv_path, NetworkConfig(),
        contact_windows=[(0, float("inf"))],
    )

    result = simulator.run()

    attempts = [
        event["packet_id"] for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]
    assert attempts == ["critical-1", "routine-1"]
    assert result["acknowledged"] == 2
    assert {p.status for p in simulator.selected_packets} == {"ACKNOWLEDGED"}


def test_packet_is_retried_after_missing_ack_without_new_status(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("retry-1", "CRITICAL")])
    policy_calls = []

    def ack_policy(packet_obj, attempt_number):
        policy_calls.append(attempt_number)
        return attempt_number >= 2

    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(ack_timeout_seconds=1),
        contact_windows=[(0, float("inf"))],
        ack_policy=ack_policy,
    )

    result = simulator.run()
    packet_obj = simulator.selected_packets[0]

    assert policy_calls == [1, 2]
    assert result["transmission_attempts"] == 2
    assert packet_obj.status == "ACKNOWLEDGED"

import pandas as pd

from app.services.dtn.dtn_simulator import DTNSimulator
from app.services.dtn.network_config import NetworkConfig


def test_packet_waits_queued_until_scheduled_blackout_ends(tmp_path):
    csv_path = tmp_path / "packets.csv"
    pd.DataFrame([{
        "packet_id": "blackout-1",
        "crew_id": "CREW-1",
        "priority": "CRITICAL",
        "payload_bytes": 100,
        "status": "QUEUED",
        "retransmit_count": 0,
        "created_ts": "2026-12-05T00:00:00Z",
        "t_s": 0,
    }]).to_csv(csv_path, index=False)

    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(),
        contact_windows=[(0, 100)],
        blackout_intervals=[(0, 20)],
    )
    result = simulator.run()

    attempts = [
        event for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]
    assert result["acknowledged"] == 1
    assert len(attempts) == 1
    assert attempts[0]["time"] == 20


def test_initial_transmission_waits_if_blackout_starts_during_transmission(tmp_path):
    csv_path = tmp_path / "packets.csv"
    pd.DataFrame([packet("overlap-1", "CRITICAL")]).to_csv(csv_path, index=False)
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(),
        contact_windows=[(0, 100)],
        blackout_intervals=[(0.005, 20)],
    )

    result = simulator.run()
    attempts = [
        event for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]
    assert result["acknowledged"] == 1
    assert len(attempts) == 1
    assert attempts[0]["time"] == 20


def test_retry_waits_until_scheduled_blackout_ends(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("blackout-retry", "CRITICAL")])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(ack_timeout_seconds=40),
        contact_windows=[(0, 100)],
        blackout_intervals=[(0.005, 50)],
        ack_policy=lambda packet_obj, attempt: attempt >= 2,
    )

    result = simulator.run()
    attempts = [
        event for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]
    deferred = [
        event for event in simulator.simulation_events
        if event["event"] == "BLACKOUT_RETRY_DEFERRED"
    ]

    assert result["acknowledged"] == 1
    assert len(attempts) == 2
    assert deferred[0]["time"] == 0
    assert deferred[0]["retry_at"] == 50
    assert attempts[0]["time"] == 50
    assert attempts[1]["time"] == 90.0125


def test_retries_continue_beyond_three_timeouts_until_ack(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("many-retries", "CRITICAL")])
    policy_calls = []

    def ack_on_fifth_attempt(packet_obj, attempt_number):
        policy_calls.append(attempt_number)
        return attempt_number >= 5

    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(ack_timeout_seconds=1),
        contact_windows=[(0, float("inf"))],
        ack_policy=ack_on_fifth_attempt,
    )

    result = simulator.run()

    assert policy_calls == [1, 2, 3, 4, 5]
    assert result["transmission_attempts"] == 5
    assert result["acknowledged"] == 1
    assert simulator.selected_packets[0].retransmit_count == 4


def test_lost_ack_retry_suppresses_duplicate_destination_delivery(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("dedupe-1", "CRITICAL")])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(ack_timeout_seconds=1),
        contact_windows=[(0, float("inf"))],
        ack_policy=lambda packet_obj, attempt: attempt >= 2,
    )

    result = simulator.run()
    events = [event["event"] for event in simulator.simulation_events]

    assert result["acknowledged"] == 1
    assert events.count("DESTINATION_DELIVERED") == 1
    assert events.count("DUPLICATE_SUPPRESSED") == 1
    # The receiver sends an ACK for the first delivery and resends one
    # when the retry is recognized as a duplicate.
    assert events.count("DESTINATION_ACK_SENT") == 1
    assert events.count("DUPLICATE_ACK_RESENT") == 1


def test_storage_capacity_defers_packet_without_dropping_it(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("capacity-1", "ROUTINE"),
        packet("capacity-2", "CRITICAL"),
    ])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(storage_capacity_bytes=100),
        contact_windows=[(0, float("inf"))],
    )

    result = simulator.run()
    events = [event["event"] for event in simulator.simulation_events]

    assert result["acknowledged"] == 2
    assert "STORAGE_CAPACITY_BLOCKED" in events
    assert result["storage_used_bytes"] == 0


def test_new_critical_arrival_precedes_waiting_lower_priority_packets(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("advisory-1", "ADVISORY", t_s=0),
        packet("routine-1", "ROUTINE", t_s=0),
        packet("critical-late", "CRITICAL", t_s=0.005),
    ])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(),
        contact_windows=[(0, float("inf"))],
    )

    simulator.run()
    attempts = [
        event["packet_id"] for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]

    assert attempts == ["advisory-1", "critical-late", "routine-1"]


def test_restart_restores_packet_retry_and_simulation_clock(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("restart-1", "CRITICAL")])
    config = NetworkConfig(packet_ttl_seconds=1, ack_timeout_seconds=2)

    first_run = DTNSimulator(
        csv_path,
        config,
        contact_windows=[(0, float("inf"))],
        ack_policy=lambda packet_obj, attempt: False,
    )
    first_result = first_run.run()
    assert first_result["still_queued"] == 1

    resumed = DTNSimulator(
        csv_path,
        config,
        contact_windows=[(0, float("inf"))],
        ack_policy=lambda packet_obj, attempt: True,
    )
    resumed_result = resumed.run()

    assert resumed_result["acknowledged"] == 1
    assert any(
        event["event"] == "DUPLICATE_SUPPRESSED"
        for event in resumed.simulation_events
    )


def test_storage_reserves_room_for_later_critical_packet(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("routine-first", "ROUTINE", t_s=0),
        packet("critical-later", "CRITICAL", t_s=1),
    ])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(storage_capacity_bytes=100),
        contact_windows=[(0, float("inf"))],
    )

    result = simulator.run()
    attempts = [
        event["packet_id"] for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]

    assert result["acknowledged"] == 2
    assert attempts == ["critical-later", "routine-first"]



def test_critical_arrival_waits_for_active_transmission_then_preempts_queue(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("critical-active", "CRITICAL", t_s=0),
        packet("advisory-waiting", "ADVISORY", t_s=0),
        packet("routine-waiting", "ROUTINE", t_s=0),
        packet("critical-arrives", "CRITICAL", t_s=0.1),
    ])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(data_rate_bps=640, latency_seconds=2),
        contact_windows=[(0, float("inf"))],
    )
    simulator.run()
    attempts = [
        event for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]
    assert [event["packet_id"] for event in attempts] == [
        "critical-active", "critical-arrives", "advisory-waiting",
        "routine-waiting"
    ]
    assert attempts[1]["time"] >= 1.25


def test_critical_arrival_transmits_while_previous_packet_awaits_ack(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("routine-awaiting-ack", "ROUTINE", t_s=0),
        packet("critical-arrives", "CRITICAL", t_s=0.02),
    ])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(data_rate_bps=64000, latency_seconds=2),
        contact_windows=[(0, float("inf"))],
    )
    simulator.run()
    attempts = [
        event for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]
    ack_events = [
        event for event in simulator.simulation_events
        if event["event"] == "FINAL_ACK_RECEIVED"
    ]
    assert attempts[1]["packet_id"] == "critical-arrives"
    assert attempts[1]["time"] < ack_events[0]["time"]


def test_data_transmissions_never_overlap(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("packet-a", "CRITICAL", t_s=0),
        packet("packet-b", "ROUTINE", t_s=0),
        packet("packet-c", "ADVISORY", t_s=0),
    ])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(data_rate_bps=6400),
        contact_windows=[(0, float("inf"))],
    )
    simulator.run()
    starts = [
        event for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]
    duration = 100 * 8 / 6400
    for previous, following in zip(starts, starts[1:]):
        assert following["time"] >= previous["time"] + duration


def test_ack_can_arrive_after_another_packet_starts_transmitting(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("packet-a", "ROUTINE", t_s=0),
        packet("packet-b", "CRITICAL", t_s=0),
    ])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(data_rate_bps=64000, latency_seconds=2),
        contact_windows=[(0, float("inf"))],
    )
    simulator.run()
    attempts = [
        event for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]
    ack_a = next(
        event for event in simulator.simulation_events
        if event["event"] == "FINAL_ACK_RECEIVED"
        and event["packet_id"] == "packet-a"
    )
    assert attempts[1]["time"] < ack_a["time"]


def test_retry_starts_at_timeout_without_a_second_timeout_delay(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("retry-timing", "CRITICAL")])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(data_rate_bps=64000, ack_timeout_seconds=1),
        contact_windows=[(0, float("inf"))],
        ack_policy=lambda packet_obj, attempt: attempt >= 2,
    )
    simulator.run()
    attempts = [
        event for event in simulator.simulation_events
        if event["event"] == "TRANSMISSION_ATTEMPT"
    ]
    timeout = next(
        event for event in simulator.simulation_events
        if event["event"] == "ACK_TIMEOUT"
    )
    assert attempts[1]["time"] == timeout["time"]


def test_restart_restores_pending_ack_event_and_link_state(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("pending-ack-restart", "CRITICAL")])
    config = NetworkConfig(data_rate_bps=64000, latency_seconds=2)
    first = DTNSimulator(
        csv_path, config, contact_windows=[(0, float("inf"))]
    )
    first.load_and_select_packets()
    first.admit_arriving_packets()
    first._attempt_transmission(first.active_packets["pending-ack-restart"])

    resumed = DTNSimulator(
        csv_path, config, contact_windows=[(0, float("inf"))]
    )
    result = resumed.run()
    assert result["acknowledged"] == 1
    assert any(
        event["event"] == "FINAL_ACK_RECEIVED"
        and event["packet_id"] == "pending-ack-restart"
        for event in resumed.simulation_events
    )


def test_noncritical_bundle_ttl_runs_while_waiting_for_storage(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("occupies-storage", "CRITICAL", t_s=0),
        packet("expires-before-storage", "ROUTINE", t_s=0),
        packet("later-critical", "CRITICAL", t_s=50),
    ])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(storage_capacity_bytes=100, packet_ttl_seconds=2),
        contact_windows=[],
    )
    result = simulator.run()

    routine = next(p for p in simulator.selected_packets
                   if p.packet_id == "expires-before-storage")
    assert routine.retention_expired is True
    assert result["expired"] == 1
    assert result["still_queued"] == 2
    expired_events = [e for e in simulator.simulation_events
                      if e["event"] == "RETENTION_EXPIRED"]
    assert len(expired_events) == 1
    assert expired_events[0]["time"] == 2


def test_bundle_ttl_starts_at_creation_before_later_arrival(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [
        packet("created-first", "CRITICAL", t_s=0),
        packet("created-later", "ROUTINE", t_s=5),
    ])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(packet_ttl_seconds=2),
        contact_windows=[],
    )
    result = simulator.run()

    routine = next(p for p in simulator.selected_packets
                   if p.packet_id == "created-later")
    assert routine.retention_expired is True
    assert result["expired"] == 1
    assert result["acknowledged"] == 0
    assert result["still_queued"] == 1


def test_destination_delivery_includes_one_way_propagation_delay(tmp_path):
    csv_path = tmp_path / "packets.csv"
    write_packets(csv_path, [packet("propagation-1", "CRITICAL")])
    simulator = DTNSimulator(
        csv_path,
        NetworkConfig(data_rate_bps=800, latency_seconds=3),
        contact_windows=[(0, float("inf"))],
    )
    simulator.run()

    attempt = next(e for e in simulator.simulation_events
                   if e["event"] == "TRANSMISSION_ATTEMPT")
    delivered = next(e for e in simulator.simulation_events
                     if e["event"] == "DESTINATION_DELIVERED")
    acked = next(e for e in simulator.simulation_events
                 if e["event"] == "FINAL_ACK_RECEIVED")
    transmission_end = attempt["time"] + (100 * 8 / 800)

    assert delivered["time"] == transmission_end + 3
    assert acked["time"] == transmission_end + 6
