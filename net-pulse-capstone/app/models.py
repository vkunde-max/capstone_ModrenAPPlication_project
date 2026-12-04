import ipaddress
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


DeviceType = Literal["router", "switch", "server"]
DeviceStatus = Literal["online", "offline"]


class IPv4Model(BaseModel):
    @field_validator("ip_address", check_fields=False)
    @classmethod
    def validate_ipv4(cls, value: str) -> str:
        try:
            parsed = ipaddress.ip_address(value)
        except ValueError as error:
            raise ValueError("ip_address must be a valid IPv4 address") from error
        if not isinstance(parsed, ipaddress.IPv4Address):
            raise ValueError("ip_address must be a valid IPv4 address")
        return str(parsed)


class DeviceCreate(IPv4Model):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "name": "Core router",
                    "device_type": "router",
                    "ip_address": "192.168.1.1",
                    "status": "online",
                }
            ]
        }
    )

    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ]
    device_type: DeviceType
    ip_address: str
    status: DeviceStatus = "online"


class DeviceResponse(IPv4Model):
    device_id: int
    name: str
    device_type: DeviceType
    ip_address: str
    status: DeviceStatus = "online"


class StatusUpdate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"status": "offline"}]}
    )

    status: DeviceStatus


class AlertResponse(BaseModel):
    device_id: int
    message: str
    timestamp: datetime


class HealthResponse(BaseModel):
    status: Literal["ok"]


class DeviceSummary(BaseModel):
    total_devices: int
    online_count: int
    offline_count: int
    device_types: list[DeviceType]


class ProbeResponse(BaseModel):
    device_id: str
    reachable: bool
    simulated: bool