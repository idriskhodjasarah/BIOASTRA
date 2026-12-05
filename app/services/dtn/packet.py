from dataclasses import dataclass

VALID_PRIORITIES = {"CRITICAL", "ADVISORY", "ROUTINE"}
HISTORICAL_STATUSES = {"ACKNOWLEDGED", "QUEUED"}
PACKET_STATUSES = {"QUEUED", "ACKNOWLEDGED"}


@dataclass
class Packet:
    packet_id: str
    crew_id: str
    priority: str
    payload_bytes: int
    historical_status: str
    created_ts: str
    t_s: float
    historical_retransmit_count: int = 0
    retransmit_count: int = 0
    ttl_remaining: float | None = None
    status: str = ""
    retention_expired: bool = False
    retry_not_before: float = 0.0

    def __post_init__(self):
        self.priority = self.priority.upper()
        self.historical_status = self.historical_status.upper()
        if self.historical_status not in HISTORICAL_STATUSES:
            raise ValueError(f"Invalid historical status: {self.historical_status}")
        if self.priority not in VALID_PRIORITIES:
            raise ValueError(f"Invalid priority: {self.priority}")
        if not self.packet_id or not self.crew_id:
            raise ValueError("packet_id and crew_id cannot be empty")
        if self.payload_bytes <= 0:
            raise ValueError("payload_bytes must be positive")
        if self.historical_retransmit_count < 0 or self.retransmit_count < 0:
            raise ValueError("Retransmission counts cannot be negative")
        if self.t_s < 0:
            raise ValueError("t_s cannot be negative")
        if self.ttl_remaining is not None and self.ttl_remaining < 0:
            raise ValueError("ttl_remaining cannot be negative")
        if self.retry_not_before < 0:
            raise ValueError("retry_not_before cannot be negative")
        self.status = (self.status or self.historical_status).upper()
        if self.status not in PACKET_STATUSES:
            raise ValueError(f"Invalid packet status: {self.status}")

    def initialize_ttl(self, ttl_seconds):
        """Critical packets have no automatic TTL; others use the configured TTL."""
        if ttl_seconds <= 0:
            raise ValueError("TTL must be positive")
        self.ttl_remaining = None if self.priority == "CRITICAL" else float(ttl_seconds)
        self.retention_expired = False
        self.retry_not_before = 0.0

    def decrease_ttl(self, elapsed_seconds):
        if elapsed_seconds < 0:
            raise ValueError("Elapsed time cannot be negative")
        if self.priority == "CRITICAL" or self.status == "ACKNOWLEDGED":
            return False
        if self.ttl_remaining is None or self.retention_expired:
            return self.retention_expired
        self.ttl_remaining = max(0.0, self.ttl_remaining - elapsed_seconds)
        if self.ttl_remaining == 0:
            self.retention_expired = True
            return True
        return False

    def reset_for_replay(self):
        """Reset simulation-only metadata while preserving the source record."""
        self.status = "QUEUED"
        self.retransmit_count = 0
        self.ttl_remaining = None
        self.retention_expired = False
