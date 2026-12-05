from app.services.dtn.packet import Packet
from app.services.dtn.network_config import NetworkConfig
from app.services.dtn.contact_manager import ContactManager
from app.services.dtn.transmission_manager import TransmissionManager


def create_packet():
    return Packet(
        packet_id="PKT-TEST-001",
        crew_id="AST-01",
        priority="CRITICAL",
        payload_bytes=2000,
        historical_status="QUEUED",
        created_ts="2026-11-10 00:00:00+00:00",
        t_s=0,
    )


def test_transmission_returns_ack_event_without_extra_packet_status():
    manager = TransmissionManager(NetworkConfig(), ContactManager([(0, 1000)]))
    packet = create_packet()
    result = manager.transmit_packet(packet, current_time=10, ack_received=True)

    assert result["status"] == "ACKNOWLEDGED"
    assert result["ack_time"] > 10
    assert packet.status == "QUEUED"
    manager.record_acknowledgement(packet)
    assert packet.status == "ACKNOWLEDGED"


def test_missing_ack_schedules_timeout_and_keeps_packet_queued():
    manager = TransmissionManager(NetworkConfig(), ContactManager([(0, 1000)]))
    packet = create_packet()
    result = manager.transmit_packet(packet, current_time=10, ack_received=False)

    assert result["status"] == "NO_ACK"
    assert result["timeout_time"] > 10
    assert packet.status == "QUEUED"


def test_transmission_is_blocked_if_it_cannot_fit_contact():
    manager = TransmissionManager(NetworkConfig(), ContactManager([(0, 0.1)]))
    packet = create_packet()
    result = manager.transmit_packet(packet, current_time=0, ack_received=True)
    assert result["status"] == "BLOCKED"
    assert packet.status == "QUEUED"
