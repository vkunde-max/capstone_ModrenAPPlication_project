from app.models import (
    AlertResponse,
    DeviceCreate,
    DeviceResponse,
    DeviceStatus,
    DeviceType,
    StatusUpdate,
)


class InMemoryDeviceRepository:
    def __init__(self) -> None:
        self._devices: dict[int, DeviceResponse] = {}
        self._alerts: list[AlertResponse] = []
        self._next_id = 1

    def add_device(self, data: DeviceCreate | DeviceResponse) -> DeviceResponse:
        if isinstance(data, DeviceResponse):
            device = data.model_copy(deep=True)
            self._next_id = max(self._next_id, device.device_id + 1)
        else:
            device = DeviceResponse(device_id=self._next_id, **data.model_dump())
            self._next_id += 1
        self._devices[device.device_id] = device
        return device.model_copy(deep=True)

    def list_devices(
        self,
        status: DeviceStatus | None = None,
        device_type: DeviceType | None = None,
        search: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[DeviceResponse]:
        devices = sorted(self._devices.values(), key=lambda device: device.device_id)
        if status is not None:
            devices = [device for device in devices if device.status == status]
        if device_type is not None:
            devices = [device for device in devices if device.device_type == device_type]
        if search is not None:
            needle = search.casefold()
            devices = [
                device
                for device in devices
                if needle in device.name.casefold()
                or needle in device.ip_address.casefold()
            ]
        if offset is not None:
            devices = devices[offset:]
        if limit is not None:
            devices = devices[:limit]
        return [device.model_copy(deep=True) for device in devices]

    def get_device(self, device_id: int) -> DeviceResponse | None:
        device = self._devices.get(device_id)
        return device.model_copy(deep=True) if device is not None else None

    def update_status(
        self, device_id: int, data: StatusUpdate
    ) -> DeviceResponse | None:
        device = self._devices.get(device_id)
        if device is None:
            return None

        updated = device.model_copy(update=data.model_dump(), deep=True)
        self._devices[device_id] = updated
        return updated.model_copy(deep=True)

    def save_alert(self, alert: AlertResponse) -> AlertResponse:
        saved_alert = alert.model_copy(deep=True)
        self._alerts.append(saved_alert)
        return saved_alert.model_copy(deep=True)

    def list_alerts(self) -> list[AlertResponse]:
        return [alert.model_copy(deep=True) for alert in self._alerts]

    def delete_device(self, device_id: int) -> DeviceResponse | None:
        device = self._devices.pop(device_id, None)
        return device.model_copy(deep=True) if device is not None else None