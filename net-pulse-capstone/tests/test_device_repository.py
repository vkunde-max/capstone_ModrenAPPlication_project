from uuid import uuid4

from app.models import AlertResponse, DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository


def test_devices_and_alerts_are_isolated_and_returned_as_copies() -> None:
    repository = InMemoryDeviceRepository()
    other_repository = InMemoryDeviceRepository()
    device = DeviceResponse(
        device_id=uuid4(),
        name="Edge Router",
        device_type="router",
        ip_address="192.168.1.1",
    )

    returned_device = repository.add_device(device)
    returned_device.name = "Changed outside repository"
    fetched_device = repository.get_device(device.device_id)
    assert fetched_device is not None
    assert fetched_device.name == "Edge Router"

    fetched_device.status = "offline"
    assert repository.get_device(device.device_id).status == "online"

    updated_device = repository.update_status(device.device_id, "offline")
    assert updated_device is not None
    assert updated_device.status == "offline"
    assert repository.list_devices()[0].status == "offline"
    assert other_repository.list_devices() == []

    alert = AlertResponse(device_id=device.device_id, message="Device unreachable")
    returned_alert = repository.save_alert(alert)
    returned_alert.message = "Changed outside repository"
    listed_alerts = repository.list_alerts(device.device_id)
    assert len(listed_alerts) == 1
    assert listed_alerts[0].message == "Device unreachable"
    assert other_repository.list_alerts() == []


def test_update_status_returns_none_for_unknown_device() -> None:
    repository = InMemoryDeviceRepository()

    assert repository.update_status(uuid4(), "offline") is None
