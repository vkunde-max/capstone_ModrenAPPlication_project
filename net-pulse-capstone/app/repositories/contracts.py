from typing import Protocol

from app.models import (
    AlertResponse,
    DeviceCreate,
    DeviceResponse,
    DeviceStatus,
    DeviceType,
    StatusUpdate,
)


class DeviceRepository(Protocol):
    def add_device(self, data: DeviceCreate | DeviceResponse) -> DeviceResponse: ...

    def list_devices(
        self,
        status: DeviceStatus | None = None,
        device_type: DeviceType | None = None,
        search: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[DeviceResponse]: ...

    def get_device(self, device_id: int) -> DeviceResponse | None: ...

    def update_status(
        self, device_id: int, data: StatusUpdate
    ) -> DeviceResponse | None: ...

    def save_alert(self, alert: AlertResponse) -> AlertResponse: ...

    def list_alerts(self) -> list[AlertResponse]: ...

    def delete_device(self, device_id: int) -> DeviceResponse | None: ...