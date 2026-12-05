class TransmissionManager:
    """Simulates transmission attempts and final-destination ACK timing."""

    def __init__(self, config, contact_manager):
        self.config = config
        self.contact_manager = contact_manager
        self.transmitted_packets = []
        self.acknowledged_packets = []

    def transmission_duration(self, packet):
        return (packet.payload_bytes * 8) / self.config.data_rate_bps

    def transmit_packet(self, packet, current_time, ack_received=True):
        """Return an attempt result; packet status changes only on final ACK."""
        duration = self.transmission_duration(packet)
        if not self.contact_manager.can_transmit(current_time, duration):
            return {"status": "BLOCKED", "packet_id": packet.packet_id}

        self.transmitted_packets.append(packet.packet_id)
        ack_time = current_time + duration + (2 * self.config.latency_seconds)
        if ack_received:
            return {
                "status": "ACKNOWLEDGED",
                "packet_id": packet.packet_id,
                "transmission_time": duration,
                "ack_time": ack_time,
            }

        return {
            "status": "NO_ACK",
            "packet_id": packet.packet_id,
            "transmission_time": duration,
            "timeout_time": current_time + duration + self.config.ack_timeout_seconds,
        }

    def record_acknowledgement(self, packet):
        if packet.status != "ACKNOWLEDGED":
            packet.status = "ACKNOWLEDGED"
            self.acknowledged_packets.append(packet.packet_id)
