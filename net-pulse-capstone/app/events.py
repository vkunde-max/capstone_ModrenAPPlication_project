from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.models import AlertResponse
from app.repositories.contracts import DeviceRepository


@dataclass(frozen=True)
class DeviceEvent:
    event_type: str
    device_id: int
    payload: dict[str, Any]


EventHandler = Callable[[DeviceEvent], None]


class EventBus:
    def __init__(self) -> None:
        self._handlers: list[EventHandler] = []

    def subscribe(self, handler: EventHandler) -> None:
        self._handlers.append(handler)

    def publish(self, event: DeviceEvent) -> None:
        for handler in self._handlers:
            handler(event)


def create_offline_alert(
    repository: DeviceRepository, device_id: int
) -> None:
    repository.save_alert(
        AlertResponse(
            device_id=device_id,
            message=f"Device {device_id} went offline.",
            timestamp=datetime.now(timezone.utc),
        )
    )