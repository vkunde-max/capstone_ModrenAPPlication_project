from fastapi import Depends

from app.db.database import Session, get_session
from app.repositories.contracts import DeviceRepository
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService


def get_device_service(
    session: Session = Depends(get_session, scope="function"),
) -> DeviceService:
    repository: DeviceRepository = SQLAlchemyDeviceRepository(session)
    return DeviceService(repository)