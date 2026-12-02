from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from app.models import AlertResponse
from app.repositories.contracts import DeviceRepository


@dataclass(frozen=True)
class DeviceCreated:
    device_id: UUID


@dataclass(frozen=True)
class DeviceDeleted:
    device_id: UUID


class EventBus:
    def __init__(self) -> None:
        self._handlers: list[Callable[[object], None]] = []

    def subscribe(self, handler: Callable[[object], None]) -> None:
        self._handlers.append(handler)

    def publish(self, event: object) -> None:
        for handler in self._handlers:
            handler(event)


def create_offline_alert(
    repository: DeviceRepository, device_id: UUID
) -> None:
    alert = AlertResponse(
        device_id=device_id,
        message=f"Device {device_id} went offline.",
        timestamp=datetime.now(timezone.utc),
    )
    repository.save_alert(alert)
