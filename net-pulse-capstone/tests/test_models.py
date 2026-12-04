import pytest
from pydantic import ValidationError

from app.models import AlertResponse, DeviceCreate, DeviceResponse, StatusUpdate


def test_device_models_validate_ipv4_and_default_status() -> None:
    device = DeviceCreate(
        name="Router",
        device_type="router",
        ip_address="192.168.1.1",
    )
    response = DeviceResponse(device_id=1, **device.model_dump())

    assert device.status == "online"
    assert response.model_dump() == {
        "device_id": 1,
        "name": "Router",
        "device_type": "router",
        "ip_address": "192.168.1.1",
        "status": "online",
    }


@pytest.mark.parametrize("ip_address", ["not-an-ip", "2001:db8::1"])
def test_device_models_reject_non_ipv4_addresses(ip_address: str) -> None:
    with pytest.raises(ValidationError):
        DeviceCreate(name="Device", device_type="server", ip_address=ip_address)


def test_device_create_rejects_undeclared_device_id() -> None:
    with pytest.raises(ValidationError, match="device_id"):
        DeviceCreate(
            device_id="SW-102",
            name="Floor Switch",
            device_type="switch",
            ip_address="192.168.10.2",
        )


def test_status_update_and_alert_response_fields() -> None:
    status_update = StatusUpdate(status="offline")
    alert = AlertResponse(
        device_id=1,
        message="Device went offline",
        timestamp="2026-11-30T12:00:00Z",
    )

    assert status_update.status == "offline"
    assert alert.device_id == 1
    assert alert.timestamp.year == 2026