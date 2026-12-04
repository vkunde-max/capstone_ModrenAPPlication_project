from fastapi import Depends

from app.db.database import get_session
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService


def get_device_repository(
	session=Depends(get_session, scope="function"),
) -> SQLAlchemyDeviceRepository:
	return SQLAlchemyDeviceRepository(session)


def get_device_service(
	session=Depends(get_session, scope="function"),
) -> DeviceService:
	return DeviceService(SQLAlchemyDeviceRepository(session))