from app.services.dtn.packet import Packet
from app.services.dtn.packet_store import PacketStore


def make_packet():
    return Packet(
        packet_id="persistent-1",
        crew_id="CREW-1",
        priority="CRITICAL",
        payload_bytes=128,
        historical_status="QUEUED",
        created_ts="2026-12-05T00:00:00Z",
        t_s=0,
    )


def test_packet_state_survives_store_recreation(tmp_path):
    path = tmp_path / "dtn.sqlite3"
    first_store = PacketStore(path)
    packet = make_packet()
    packet.retransmit_count = 2
    first_store.save_packet(packet)

    second_store = PacketStore(path)
    restored = second_store.get_packet(packet.packet_id)

    assert restored is not None
    assert restored.status == "QUEUED"
    assert restored.retransmit_count == 2
    assert second_store.pending_bytes() == 128


def test_destination_delivery_registry_is_idempotent(tmp_path):
    store = PacketStore(tmp_path / "dtn.sqlite3")

    assert store.record_delivery("packet-1", 12.5) is True
    assert store.record_delivery("packet-1", 20.0) is False
    assert store.was_delivered("packet-1")
