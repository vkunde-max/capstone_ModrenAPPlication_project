from uuid import UUID, uuid4

import structlog

from app.events import (
    DeviceCreated,
    DeviceDeleted,
    EventBus,
    create_offline_alert,
)
from app.models import (
    DeviceCreate,
    DeviceResponse,
    DeviceStatus,
    DeviceSummaryResponse,
    DeviceType,
    StatusUpdate,
)
from app.repositories.contracts import DeviceRepository

logger = structlog.get_logger(__name__)


class DeviceAlreadyExistsError(Exception):
    def __init__(self, message: str = "", *, device_id: UUID | None = None) -> None:
        super().__init__(message)
        self.device_id = device_id


class DeviceNotFoundError(Exception):
    def __init__(self, message: str = "", *, device_id: UUID | None = None) -> None:
        super().__init__(message)
        self.device_id = device_id


class DeviceService:
    def __init__(self, repository: DeviceRepository) -> None:
        self.repository = repository
        self.event_bus = EventBus()

    @staticmethod
    def _device_not_found(device_id: UUID) -> DeviceNotFoundError:
        return DeviceNotFoundError(
            f"Device {device_id} not found", device_id=device_id
        )

    def register(self, device: DeviceCreate | DeviceResponse) -> DeviceResponse:
        if isinstance(device, DeviceResponse):
            registered_device = device
        else:
            registered_device = DeviceResponse(
                device_id=uuid4(), **device.model_dump()
            )

        if self.repository.get_device(registered_device.device_id) is not None:
            raise DeviceAlreadyExistsError(
                f"Device {registered_device.device_id} already exists",
                device_id=registered_device.device_id,
            )

        registered_device = self.repository.add_device(registered_device)
        self.event_bus.publish(DeviceCreated(device_id=registered_device.device_id))
        logger.info("device_registered", device_id=str(registered_device.device_id))
        return registered_device

    def list(self) -> list[DeviceResponse]:
        return self.repository.list_devices()

    def get_device_summary(self) -> DeviceSummaryResponse:
        devices = self.repository.list_devices()
        status_counts: dict[DeviceStatus, int] = {"online": 0, "offline": 0}
        device_types: set[DeviceType] = set()

        for device in devices:
            status_counts[device.status] += 1
            device_types.add(device.device_type)

        return DeviceSummaryResponse(
            total_devices=len(devices),
            online_count=status_counts["online"],
            offline_count=status_counts["offline"],
            device_types=sorted(device_types),
        )

    def get_device(self, device_id: UUID) -> DeviceResponse:
        device = self.repository.get_device(device_id)
        if device is None:
            raise self._device_not_found(device_id)
        return device

    def get(self, device_id: UUID) -> DeviceResponse:
        return self.get_device(device_id)

    def update_status(
        self, device_id: UUID, status: DeviceStatus | StatusUpdate
    ) -> DeviceResponse:
        current_device = self.repository.get_device(device_id)
        if current_device is None:
            raise self._device_not_found(device_id)

        new_status = status.status if isinstance(status, StatusUpdate) else status
        updated_device = self.repository.update_status(device_id, new_status)
        if updated_device is None:
            raise self._device_not_found(device_id)

        if current_device.status != updated_device.status:
            logger.info(
                "device_status_changed",
                device_id=str(device_id),
                previous_status=current_device.status,
                status=updated_device.status,
            )

        if current_device.status == "online" and updated_device.status == "offline":
            create_offline_alert(self.repository, device_id)
            logger.info("offline_alert_created", device_id=str(device_id))

        return updated_device

    def delete(self, device_id: UUID) -> None:
        device = self.repository.delete_device(device_id)
        if device is None:
            raise self._device_not_found(device_id)
        self.event_bus.publish(DeviceDeleted(device_id=device_id))
