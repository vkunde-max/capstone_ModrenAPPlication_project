import json
import logging
from datetime import datetime

import pytest

from app.logging_config import configure_logging
from app.models import DeviceCreate, DeviceResponse, StatusUpdate
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


@pytest.fixture
def repository() -> InMemoryDeviceRepository:
    return InMemoryDeviceRepository()


@pytest.fixture
def service(repository: InMemoryDeviceRepository) -> DeviceService:
    configure_logging()
    return DeviceService(repository)


def test_register_stores_device(
    service: DeviceService, repository: InMemoryDeviceRepository
) -> None:
    device = DeviceResponse(
        device_id=42,
        name="Router",
        device_type="router",
        ip_address="10.0.0.1",
    )

    assert service.register(device) == device
    assert repository.get_device(device.device_id) == device


def test_register_rejects_duplicate_device_ids(service: DeviceService) -> None:
    device = DeviceResponse(
        device_id=42,
        name="Router",
        device_type="router",
        ip_address="10.0.0.1",
    )
    service.register(device)

    with pytest.raises(DeviceAlreadyExistsError):
        service.register(device)


def test_registration_logs_only_event_and_device_id(
    service: DeviceService, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.device_service")
    device = DeviceResponse(
        device_id=42,
        name="sensitive-name",
        device_type="router",
        ip_address="10.0.0.1",
    )

    service.register(device)
    created = service.create_device(
        DeviceCreate(name="secret-token", device_type="server", ip_address="10.0.0.2")
    )
    with pytest.raises(DeviceAlreadyExistsError):
        service.register(device)

    assert len(caplog.records) == 2
    for record, device_id in zip(caplog.records, [42, created.device_id]):
        event = json.loads(record.getMessage())
        assert record.levelno == logging.INFO
        assert set(event) == {"event", "level", "timestamp", "device_id"}
        assert event["event"] == "device_registered"
        assert event["level"] == "info"
        assert event["device_id"] == device_id
        assert datetime.fromisoformat(event["timestamp"]).utcoffset().total_seconds() == 0


@pytest.mark.parametrize("operation", ["get", "update_status", "delete_device"])
def test_missing_device_preserves_id_without_logging_in_service(
    service: DeviceService, caplog: pytest.LogCaptureFixture, operation: str
) -> None:
    with pytest.raises(DeviceNotFoundError, match="Device 999 was not found") as error:
        if operation == "update_status":
            service.update_status(999, StatusUpdate(status="offline"))
        else:
            getattr(service, operation)(999)

    assert error.value.device_id == 999
    assert caplog.records == []


def test_empty_device_summary(service: DeviceService) -> None:
    summary = service.get_device_summary()

    assert summary.total_devices == 0
    assert summary.online_count == 0
    assert summary.offline_count == 0
    assert summary.device_types == []


def test_device_summary_counts_devices_and_sorts_unique_types(
    service: DeviceService,
) -> None:
    service.register(
        DeviceResponse(
            device_id=1,
            name="Router",
            device_type="router",
            ip_address="10.0.0.1",
            status="online",
        )
    )
    service.register(
        DeviceResponse(
            device_id=2,
            name="Switch",
            device_type="switch",
            ip_address="10.0.0.2",
            status="offline",
        )
    )
    service.register(
        DeviceResponse(
            device_id=3,
            name="Backup router",
            device_type="router",
            ip_address="10.0.0.3",
            status="online",
        )
    )

    summary = service.get_device_summary()

    assert summary.total_devices == 3
    assert summary.online_count == 2
    assert summary.offline_count == 1
    assert summary.device_types == ["router", "switch"]


def test_get_and_update_missing_device_raise_domain_error(
    service: DeviceService,
) -> None:
    with pytest.raises(DeviceNotFoundError):
        service.get(999)
    with pytest.raises(DeviceNotFoundError):
        service.update_status(999, StatusUpdate(status="offline"))


def test_initial_offline_registration_does_not_create_alert(
    service: DeviceService, repository: InMemoryDeviceRepository
) -> None:
    device = DeviceResponse(
        device_id=7,
        name="Offline server",
        device_type="server",
        ip_address="10.0.0.7",
        status="offline",
    )

    service.register(device)

    assert repository.list_alerts() == []


def test_online_to_offline_creates_one_alert_even_after_repeated_update(
    service: DeviceService, repository: InMemoryDeviceRepository
) -> None:
    device = DeviceResponse(
        device_id=8,
        name="Online switch",
        device_type="switch",
        ip_address="10.0.0.8",
        status="online",
    )
    service.register(device)

    service.update_status(device.device_id, StatusUpdate(status="offline"))
    assert len(repository.list_alerts()) == 1

    service.update_status(device.device_id, StatusUpdate(status="offline"))
    alerts = repository.list_alerts()
    assert len(alerts) == 1
    assert alerts[0].device_id == device.device_id
    assert alerts[0].message == "Device 8 went offline."
    assert alerts[0].timestamp.utcoffset().total_seconds() == 0


def test_failed_alert_creation_does_not_log_success_events(
    service: DeviceService,
    repository: InMemoryDeviceRepository,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    service.register(
        DeviceResponse(
            device_id=9,
            name="Router",
            device_type="router",
            ip_address="10.0.0.9",
            status="online",
        )
    )
    caplog.set_level(logging.INFO, logger="app.services.device_service")
    caplog.clear()

    def fail_save(_alert):
        raise RuntimeError("alert storage failed")

    monkeypatch.setattr(repository, "save_alert", fail_save)
    with pytest.raises(RuntimeError, match="alert storage failed"):
        service.update_status(9, StatusUpdate(status="offline"))

    assert caplog.records == []