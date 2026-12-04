from datetime import datetime, timezone

from app.models import AlertResponse, DeviceCreate, StatusUpdate
from app.repositories.device_repository import InMemoryDeviceRepository


def test_repository_returns_copies_of_devices_and_alerts() -> None:
    repository = InMemoryDeviceRepository()
    device = repository.add_device(
        DeviceCreate(name="Router", device_type="router", ip_address="10.0.0.1")
    )
    device.name = "Changed outside repository"

    retrieved = repository.get_device(device.device_id)
    assert retrieved is not None
    assert retrieved.name == "Router"

    listed = repository.list_devices()
    listed[0].status = "offline"
    assert repository.get_device(device.device_id).status == "online"

    updated = repository.update_status(
        device.device_id, StatusUpdate(status="offline")
    )
    assert updated is not None
    updated.status = "online"
    assert repository.get_device(device.device_id).status == "offline"

    alert = AlertResponse(
        device_id=device.device_id,
        message="Device is offline",
        timestamp=datetime.now(timezone.utc),
    )
    saved = repository.save_alert(alert)
    saved.message = "Changed outside repository"
    alerts = repository.list_alerts()
    assert alerts[0].message == "Device is offline"
    alerts[0].message = "Changed in returned list"
    assert repository.list_alerts()[0].message == "Device is offline"


def test_repository_storage_is_instance_scoped() -> None:
    first = InMemoryDeviceRepository()
    first.add_device(
        DeviceCreate(name="Server", device_type="server", ip_address="10.0.0.2")
    )
    second = InMemoryDeviceRepository()

    assert len(first.list_devices()) == 1
    assert second.list_devices() == []
    assert second.list_alerts() == []