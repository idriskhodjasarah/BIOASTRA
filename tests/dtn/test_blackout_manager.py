import pytest

from app.services.dtn.blackout_manager import BlackoutManager


class FakeProvider:
    def __init__(self, events):
        self.events = events

    def get_active_blackouts(self):
        return self.events


def test_scheduled_blackout_uses_half_open_intervals():
    manager = BlackoutManager([(10, 20)])
    assert not manager.is_blackout(9)
    assert manager.is_blackout(10)
    assert manager.is_blackout(19.99)
    assert not manager.is_blackout(20)


def test_external_solar_blackout_only_applies_to_hf_sunlit_link():
    provider = FakeProvider([{"severity": "R2"}])
    manager = BlackoutManager(external_provider=provider)
    assert manager.is_blackout(0, {"radio_band": "HF", "sunlit_side": True})
    assert not manager.is_blackout(0, {"radio_band": "UHF", "sunlit_side": True})
    assert not manager.is_blackout(0, {"radio_band": "HF", "sunlit_side": False})
    assert not manager.is_blackout(0)


def test_external_severity_threshold_is_configurable():
    manager = BlackoutManager(
        external_provider=FakeProvider([{"severity": "R1"}]),
        minimum_external_severity=2,
    )
    assert not manager.is_blackout(0, {"radio_band": "HF", "sunlit_side": True})


def test_provider_failure_does_not_create_a_false_blackout():
    class BrokenProvider:
        def get_active_blackouts(self):
            raise TimeoutError("provider unavailable")

    manager = BlackoutManager(external_provider=BrokenProvider())
    assert not manager.is_blackout(0, {"radio_band": "HF", "sunlit_side": True})
    assert "provider unavailable" in manager.last_provider_error


def test_invalid_intervals_are_rejected():
    with pytest.raises(ValueError):
        BlackoutManager([(10, 10)])


def test_blackout_schedule_can_be_replaced_and_extended():
    manager = BlackoutManager([(10, 20)])
    manager.add_scheduled_interval(30, 40)
    assert manager.is_scheduled_blackout(15)
    assert manager.is_scheduled_blackout(35)

    manager.replace_scheduled_intervals([(50, 60)])
    assert not manager.is_scheduled_blackout(15)
    assert manager.is_scheduled_blackout(55)

    with pytest.raises(ValueError):
        manager.replace_scheduled_intervals([(0, 10), (5, 15)])
