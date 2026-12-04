from datetime import timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import AlertRow, DeviceRow
from app.models import (
    AlertResponse,
    DeviceCreate,
    DeviceResponse,
    DeviceStatus,
    DeviceType,
    StatusUpdate,
)


class SQLAlchemyDeviceRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_device(self, data: DeviceCreate | DeviceResponse) -> DeviceResponse:
        row = DeviceRow(**data.model_dump())
        self._session.add(row)
        self._session.flush()
        return self._to_device_response(row)

    def list_devices(
        self,
        status: DeviceStatus | None = None,
        device_type: DeviceType | None = None,
        search: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[DeviceResponse]:
        statement = select(DeviceRow)
        if status is not None:
            statement = statement.where(DeviceRow.status == status)
        if device_type is not None:
            statement = statement.where(DeviceRow.device_type == device_type)
        if search is not None:
            needle = search.casefold()
            statement = statement.where(
                or_(
                    func.lower(DeviceRow.name).contains(needle, autoescape=True),
                    func.lower(DeviceRow.ip_address).contains(needle, autoescape=True),
                )
            )
        statement = statement.order_by(DeviceRow.device_id)
        if offset is not None:
            statement = statement.offset(offset)
        if limit is not None:
            statement = statement.limit(limit)
        rows = self._session.scalars(statement).all()
        return [self._to_device_response(row) for row in rows]

    def get_device(self, device_id: int) -> DeviceResponse | None:
        row = self._session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )
        return self._to_device_response(row) if row is not None else None

    def update_status(
        self, device_id: int, data: StatusUpdate
    ) -> DeviceResponse | None:
        row = self._session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )
        if row is None:
            return None

        row.status = data.status
        self._session.flush()
        return self._to_device_response(row)

    def save_alert(self, alert: AlertResponse) -> AlertResponse:
        row = AlertRow(**alert.model_dump())
        self._session.add(row)
        self._session.flush()
        return self._to_alert_response(row)

    def list_alerts(self) -> list[AlertResponse]:
        rows = self._session.scalars(
            select(AlertRow).order_by(AlertRow.alert_id)
        ).all()
        return [self._to_alert_response(row) for row in rows]

    def delete_device(self, device_id: int) -> DeviceResponse | None:
        row = self._session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )
        if row is None:
            return None

        device = self._to_device_response(row)
        self._session.delete(row)
        self._session.flush()
        return device

    @staticmethod
    def _to_device_response(row: DeviceRow) -> DeviceResponse:
        return DeviceResponse(
            device_id=row.device_id,
            name=row.name,
            device_type=row.device_type,
            ip_address=row.ip_address,
            status=row.status,
        )

    @staticmethod
    def _to_alert_response(row: AlertRow) -> AlertResponse:
        timestamp = row.timestamp
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return AlertResponse(
            device_id=row.device_id,
            message=row.message,
            timestamp=timestamp,
        )