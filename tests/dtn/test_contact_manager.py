import pytest

from app.services.dtn.contact_manager import ContactManager


def test_contact_windows():
    manager = ContactManager([(0, 100), (200, 300), (400, 500)])
    assert manager.is_contact_available(50)
    assert not manager.is_contact_available(150)
    assert manager.can_communicate(250)
    assert not manager.can_communicate(350)
    assert manager.is_contact_available(450)


def test_transmission_must_fit_inside_contact():
    manager = ContactManager([(10, 20)])
    assert manager.can_transmit(10, 10)
    assert manager.can_transmit(11, 9)
    assert not manager.can_transmit(11, 10)


def test_invalid_or_overlapping_contact_windows_are_rejected():
    with pytest.raises(ValueError):
        ContactManager([(10, 10)])
    with pytest.raises(ValueError):
        ContactManager([(0, 20), (10, 30)])
