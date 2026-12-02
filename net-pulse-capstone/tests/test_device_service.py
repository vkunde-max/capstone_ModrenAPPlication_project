import asyncio
from uuid import uuid4

import pytest

from app.models import DeviceCreate, DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.probe import simulate_device_probe
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


@pytest.fixture
def service_and_repository() -> tuple[InMemoryDeviceRepository, DeviceService]:
    repository = InMemoryDeviceRepository()
    return repository, DeviceService(repository)


def test_register_stores_device(
    service_and_repository: tuple[InMemoryDeviceRepository, DeviceService],
) -> None:
    repository, service = service_and_repository
    payload = DeviceCreate(
        name="Edge Router",
        device_type="router",
        ip_address="192.168.1.1",
    )

    device = service.register(payload)

    assert device.device_id
    assert device.status == "online"
    assert service.get(device.device_id) == device
    assert repository.list_devices() == [device]


def test_register_raises_for_duplicate_id(
    service_and_repository: tuple[InMemoryDeviceRepository, DeviceService],
) -> None:
    _, service = service_and_repository
    device = DeviceResponse(
        device_id=uuid4(),
        name="Edge Router",
        device_type="router",
        ip_address="192.168.1.1",
    )
    service.register(device)

    with pytest.raises(DeviceAlreadyExistsError):
        service.register(device)


def test_get_raises_for_missing_device(
    service_and_repository: tuple[InMemoryDeviceRepository, DeviceService],
) -> None:
    _, service = service_and_repository

    with pytest.raises(DeviceNotFoundError):
        service.get(uuid4())


def test_update_status_raises_for_missing_device(
    service_and_repository: tuple[InMemoryDeviceRepository, DeviceService],
) -> None:
    _, service = service_and_repository

    with pytest.raises(DeviceNotFoundError):
        service.update_status(uuid4(), "offline")


def test_empty_device_summary(
    service_and_repository: tuple[InMemoryDeviceRepository, DeviceService],
) -> None:
    _, service = service_and_repository

    summary = service.get_device_summary()

    assert summary.total_devices == 0
    assert summary.online_count == 0
    assert summary.offline_count == 0
    assert summary.device_types == []


def test_populated_device_summary_counts_statuses_and_sorts_unique_types(
    service_and_repository: tuple[InMemoryDeviceRepository, DeviceService],
) -> None:
    _, service = service_and_repository
    service.register(
        DeviceCreate(
            name="Router One",
            device_type="router",
            ip_address="192.168.1.1",
        )
    )
    service.register(
        DeviceCreate(
            name="Offline Server",
            device_type="server",
            ip_address="192.168.1.2",
            status="offline",
        )
    )
    service.register(
        DeviceCreate(
            name="Router Two",
            device_type="router",
            ip_address="192.168.1.3",
            status="offline",
        )
    )

    summary = service.get_device_summary()

    assert summary.total_devices == 3
    assert summary.online_count == 1
    assert summary.offline_count == 2
    assert summary.device_types == ["router", "server"]


def test_initial_offline_registration_does_not_create_alert(
    service_and_repository: tuple[InMemoryDeviceRepository, DeviceService],
) -> None:
    repository, service = service_and_repository

    device = service.register(
        DeviceCreate(
            name="Offline Server",
            device_type="server",
            ip_address="192.168.1.20",
            status="offline",
        )
    )

    assert device.status == "offline"
    assert repository.list_alerts() == []


def test_simulate_device_probe_is_deterministic_without_device_side_effects(
    service_and_repository: tuple[InMemoryDeviceRepository, DeviceService],
) -> None:
    repository, service = service_and_repository
    device = service.register(
        DeviceCreate(
            name="Probe Target",
            device_type="server",
            ip_address="192.168.1.30",
        )
    )

    result = asyncio.run(simulate_device_probe(str(device.device_id)))

    assert result == {
        "device_id": str(device.device_id),
        "reachable": True,
        "simulated": True,
    }
    assert service.get_device(device.device_id).status == "online"
    assert repository.list_alerts() == []


def test_online_to_offline_creates_one_alert_even_after_repeated_update(
    service_and_repository: tuple[InMemoryDeviceRepository, DeviceService],
) -> None:
    repository, service = service_and_repository
    device = service.register(
        DeviceCreate(
            name="Edge Router",
            device_type="router",
            ip_address="192.168.1.1",
        )
    )

    service.update_status(device.device_id, "offline")
    alerts = repository.list_alerts()
    assert len(alerts) == 1
    assert alerts[0].device_id == device.device_id
    assert alerts[0].message == f"Device {device.device_id} went offline."
    assert alerts[0].timestamp.utcoffset().total_seconds() == 0

    service.update_status(device.device_id, "offline")
    assert len(repository.list_alerts()) == 1