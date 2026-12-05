class ContactManager:
    """Manages scheduled communication windows.

    Windows are half-open intervals: start <= time < end.
    A transmission must finish before the active window closes.
    """

    def __init__(self, contact_windows):
        self.contact_windows = sorted(
            (float(start), float(end)) for start, end in contact_windows
        )
        previous_end = None
        for start, end in self.contact_windows:
            if start < 0 or end <= start:
                raise ValueError("Contact windows must have 0 <= start < end")
            if previous_end is not None and start < previous_end:
                raise ValueError("Contact windows must not overlap")
            previous_end = end

    def get_active_window(self, current_time):
        for start, end in self.contact_windows:
            if start <= current_time < end:
                return start, end
            if start > current_time:
                break
        return None

    def is_contact_available(self, current_time):
        return self.get_active_window(current_time) is not None

    def can_transmit(self, current_time, duration_seconds=0.0):
        if duration_seconds < 0:
            raise ValueError("Transmission duration cannot be negative")
        window = self.get_active_window(current_time)
        return window is not None and current_time + duration_seconds <= window[1]

    def can_communicate(self, current_time):
        """Compatibility-friendly name for checking an active contact."""
        return self.is_contact_available(current_time)
