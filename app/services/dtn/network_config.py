
from dataclasses import dataclass


@dataclass
class NetworkConfig:
    """
    Basic configuration of the BIOASTRA DTN network.
    """

    # Transmission speed (bits per second)
    data_rate_bps: int = 64_000

    # Communication propagation delay (seconds)
    latency_seconds: float = 2.0

    
    # Retention lifetime for non-critical packets (seconds)
    packet_ttl_seconds: float = 86_400


    # Maximum waiting time for an ACK (seconds)
    ack_timeout_seconds: float = 30.0

    # Onboard packet storage capacity (bytes)
    storage_capacity_bytes: int = 10_000_000

    # Optional live NOAA observed R-scale input (disabled by default)
    enable_noaa_blackouts: bool = False
    noaa_cache_seconds: int = 300
    noaa_minimum_severity: int = 1

    def __post_init__(self):

        if self.packet_ttl_seconds <= 0:
            raise ValueError("Packet TTL must be positive")
        if self.data_rate_bps <= 0:
            raise ValueError("Data rate must be positive")

        if self.latency_seconds < 0:
            raise ValueError("Latency cannot be negative")

        if self.ack_timeout_seconds <= 0:
            raise ValueError("ACK timeout must be positive")

        if self.storage_capacity_bytes <= 0:
            raise ValueError("Storage capacity must be positive")

        if self.noaa_cache_seconds < 0:
            raise ValueError("NOAA cache duration cannot be negative")
        if not 1 <= self.noaa_minimum_severity <= 5:
            raise ValueError("NOAA minimum severity must be between 1 and 5")
