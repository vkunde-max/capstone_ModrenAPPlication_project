import structlog

from app import events
from app.models import (
    DeviceCreate,
    DeviceResponse,
    DeviceStatus,
    DeviceSummary,
    DeviceType,
    StatusUpdate,
)
from app.repositories.contracts import DeviceRepository


logger = structlog.get_logger(__name__)


class _DeviceError(Exception):
    def __init__(self, message: str, *, device_id: int | None = None) -> None:
        super().__init__(message)
        self.device_id = device_id if type(device_id) is int else None


class DeviceAlreadyExistsError(_DeviceError):
    """Raised when registering a device ID that is already stored."""


class DeviceNotFoundError(_DeviceError):
    """Raised when an operation references an unknown device ID."""


def _device_not_found(device_id: int) -> DeviceNotFoundError:
    return DeviceNotFoundError(f"Device {device_id} was not found", device_id=device_id)


class DeviceService:
    def __init__(self, repository: DeviceRepository) -> None:
        self._repository = repository

    def register(self, device: DeviceResponse) -> DeviceResponse:
        if self._repository.get_device(device.device_id) is not None:
            raise DeviceAlreadyExistsError(
                f"Device {device.device_id} is already registered",
                device_id=device.device_id,
            )
        registered = self._repository.add_device(device)
        logger.info("device_registered", device_id=registered.device_id)
        return registered

    def list(
        self,
        status: DeviceStatus | None = None,
        device_type: DeviceType | None = None,
        search: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[DeviceResponse]:
        return self._repository.list_devices(
            status=status,
            device_type=device_type,
            search=search,
            limit=limit,
            offset=offset,
        )

    def get_device_summary(self) -> DeviceSummary:
        devices = self._repository.list_devices()
        status_counts = {"online": 0, "offline": 0}
        device_types = set()

        for device in devices:
            status_counts[device.status] += 1
            device_types.add(device.device_type)

        return DeviceSummary(
            total_devices=len(devices),
            online_count=status_counts["online"],
            offline_count=status_counts["offline"],
            device_types=sorted(device_types),
        )

    def get(self, device_id: int) -> DeviceResponse:
        return self.get_device(device_id)

    def get_device(self, device_id: int) -> DeviceResponse:
        device = self._repository.get_device(device_id)
        if device is None:
            raise _device_not_found(device_id)
        return device

    def create_device(self, data: DeviceCreate) -> DeviceResponse:
        duplicate = next(
            (
                device
                for device in self._repository.list_devices()
                if device.name == data.name or device.ip_address == data.ip_address
            ),
            None,
        )
        if duplicate is not None:
            raise DeviceAlreadyExistsError(
                "A device with this name or IP address is already registered "
                f"(device ID {duplicate.device_id})",
                device_id=duplicate.device_id,
            )
        registered = self._repository.add_device(data)
        logger.info("device_registered", device_id=registered.device_id)
        return registered

    def update_status(self, device_id: int, data: StatusUpdate) -> DeviceResponse:
        previous = self._repository.get_device(device_id)
        if previous is None:
            raise _device_not_found(device_id)

        device = self._repository.update_status(device_id, data)
        if device is None:
            raise _device_not_found(device_id)
        alert_created = previous.status == "online" and device.status == "offline"
        if alert_created:
            events.create_offline_alert(self._repository, device_id)
        if previous.status != device.status:
            logger.info("device_status_changed", device_id=device_id)
        if alert_created:
            logger.info("offline_alert_created", device_id=device_id)
        return device

    def delete_device(self, device_id: int) -> DeviceResponse:
        device = self._repository.delete_device(device_id)
        if device is None:
            raise _device_not_found(device_id)
        return device