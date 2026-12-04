import structlog
from fastapi import APIRouter, Depends, Query, status

from app.dependencies import get_device_service
from app.models import (
    DeviceCreate,
    DeviceResponse,
    DeviceStatus,
    DeviceSummary,
    DeviceType,
    ProbeResponse,
    StatusUpdate,
)
from app.services.probe import simulate_device_probe
from app.services.device_service import DeviceService

router = APIRouter(prefix="/devices", tags=["devices"])
logger = structlog.get_logger(__name__)
DEFAULT_PAGE_SIZE = 20


@router.get("", response_model=list[DeviceResponse])
def list_devices(
    status_filter: DeviceStatus | None = Query(default=None, alias="status"),
    device_type: DeviceType | None = None,
    search: str | None = None,
    limit: int | None = Query(default=None, ge=1, le=100),
    offset: int | None = Query(default=None, ge=0),
    service: DeviceService = Depends(get_device_service, scope="function"),
) -> list[DeviceResponse]:
    if offset is not None and limit is None:
        limit = DEFAULT_PAGE_SIZE
    return service.list(
        status=status_filter,
        device_type=device_type,
        search=search,
        limit=limit,
        offset=offset if offset is not None else (0 if limit is not None else None),
    )


@router.get("/summary", response_model=DeviceSummary)
def get_device_summary(
    service: DeviceService = Depends(get_device_service, scope="function"),
) -> DeviceSummary:
    return service.get_device_summary()


@router.post(
    "",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "A device with this ID already exists."}},
)
def create_device(
    data: DeviceCreate,
    service: DeviceService = Depends(get_device_service, scope="function"),
) -> DeviceResponse:
    logger.info("device_registration_requested")
    return service.create_device(data)


@router.get(
    "/{device_id}/probe",
    response_model=ProbeResponse,
    responses={404: {"description": "Device not found."}},
)
async def probe_device(
    device_id: int,
    service: DeviceService = Depends(get_device_service, scope="function"),
) -> ProbeResponse:
    service.get_device(device_id)
    result = await simulate_device_probe(str(device_id))
    return ProbeResponse(**result)


@router.get(
    "/{device_id}",
    response_model=DeviceResponse,
    responses={404: {"description": "Device not found."}},
)
def get_device(
    device_id: int,
    service: DeviceService = Depends(get_device_service, scope="function"),
) -> DeviceResponse:
    return service.get(device_id)


@router.patch(
    "/{device_id}/status",
    response_model=DeviceResponse,
    responses={404: {"description": "Device not found."}},
)
def update_device_status(
    device_id: int,
    data: StatusUpdate,
    service: DeviceService = Depends(get_device_service, scope="function"),
) -> DeviceResponse:
    return service.update_status(device_id, data)