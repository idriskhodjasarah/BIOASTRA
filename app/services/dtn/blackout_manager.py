"""Combines configured link outages with optional external blackout events.

Simulation-time scheduled intervals use seconds on the simulator's timeline.
External providers (for example NOAA SWPC) describe current real-world events;
only apply them when the caller supplies matching link context.
"""

class BlackoutManager:
    def __init__(self, scheduled_intervals=None, external_provider=None,
                 minimum_external_severity=1):
        self.scheduled_intervals = []
        self.replace_scheduled_intervals(scheduled_intervals or [])
        if minimum_external_severity < 1 or minimum_external_severity > 5:
            raise ValueError("Minimum external severity must be between 1 and 5")
        self.external_provider = external_provider
        self.minimum_external_severity = minimum_external_severity
        self.last_provider_error = None

    def replace_scheduled_intervals(self, intervals):
        """Atomically replace the mission-independent simulation blackout plan."""
        normalized = sorted(
            (float(start), float(end)) for start, end in intervals
        )
        previous_end = None
        for start, end in normalized:
            if start < 0 or end <= start:
                raise ValueError("Blackout intervals must have 0 <= start < end")
            if previous_end is not None and start < previous_end:
                raise ValueError("Scheduled blackout intervals must not overlap")
            previous_end = end
        self.scheduled_intervals = normalized

    def add_scheduled_interval(self, start, end):
        """Add one interval while retaining validation and sorted ordering."""
        self.replace_scheduled_intervals(
            [*self.scheduled_intervals, (start, end)]
        )

    def is_scheduled_blackout(self, current_time):
        return any(start <= current_time < end
                   for start, end in self.scheduled_intervals)

    def _external_blackout_applies(self, link_context):
        # NOAA R-scale radio-blackout alerts concern HF radio on the sunlit
        # side; do not block optical, UHF, or unspecified links by assumption.
        if not link_context:
            return False
        return (
            str(link_context.get("radio_band", "")).upper() == "HF"
            and link_context.get("sunlit_side") is True
        )

    def is_blackout(self, current_time, link_context=None):
        if self.is_scheduled_blackout(current_time):
            return True
        if self.external_provider is None or not self._external_blackout_applies(link_context):
            return False
        try:
            events = self.external_provider.get_active_blackouts()
            self.last_provider_error = None
        except Exception as exc:
            # Fail open: a provider outage must not fabricate a network outage.
            self.last_provider_error = str(exc)
            return False
        for event in events:
            severity = event.get("severity")
            try:
                level = int(str(severity).upper().removeprefix("R"))
            except (TypeError, ValueError):
                continue
            if level >= self.minimum_external_severity:
                return True
        return False

    def can_transmit(self, current_time, duration_seconds, link_context=None):
        if duration_seconds < 0:
            raise ValueError("Transmission duration cannot be negative")
        end_time = current_time + duration_seconds
        if self.is_blackout(current_time, link_context):
            return False
        # A scheduled outage beginning during transmission also blocks it.
        return not any(
            start < end_time and end > current_time
            for start, end in self.scheduled_intervals
        )

    def next_scheduled_change_after(self, current_time):
        boundaries = [
            point
            for interval in self.scheduled_intervals
            for point in interval
            if point > current_time
        ]
        return min(boundaries) if boundaries else None

    def next_retry_time(self, current_time, duration_seconds, poll_interval=1.0):
        """Return when a deferred retry should next recheck blackout status.

        Scheduled intervals are known exactly, so defer until the end of all
        intervals that overlap the proposed transmission. External blackouts
        have no known end time, so poll again after poll_interval.
        """
        candidate = float(current_time)
        while True:
            overlapping_ends = [
                end for start, end in self.scheduled_intervals
                if start < candidate + duration_seconds and end > candidate
            ]
            if not overlapping_ends:
                break
            candidate = max(overlapping_ends)
        if candidate > current_time:
            return candidate
        return float(current_time) + max(float(poll_interval), 0.001)
