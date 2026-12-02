import asyncio
import json

from app.models import DeviceCreate
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import DeviceService
from app.services.probe import simulate_device_probe


async def main() -> None:
    repository = InMemoryDeviceRepository()
    service = DeviceService(repository)

    router = service.register(
        DeviceCreate(
            name="Branch Router",
            device_type="router",
            ip_address="192.0.2.10",
        )
    )
    server = service.register(
        DeviceCreate(
            name="Application Server",
            device_type="server",
            ip_address="192.0.2.11",
        )
    )
    service.update_status(router.device_id, "offline")
    probe_result = await simulate_device_probe(str(server.device_id))

    result = {
        "devices": [device.model_dump(mode="json") for device in service.list()],
        "alerts": [alert.model_dump(mode="json") for alert in repository.list_alerts()],
        "probe": probe_result,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    asyncio.run(main())