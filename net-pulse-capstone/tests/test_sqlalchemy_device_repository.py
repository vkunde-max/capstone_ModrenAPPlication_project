from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.database import Base
from app.db.models import AlertRow, DeviceRow
from app.models import AlertResponse, DeviceResponse
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


@pytest.fixture
def repository_session(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'repository-test.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        yield SQLAlchemyDeviceRepository(session), session
    engine.dispose()


def test_device_repository_methods(repository_session) -> None:
    repository, session = repository_session
    device = DeviceResponse(
        device_id=uuid4(),
        name="Edge Router",
        device_type="router",
        ip_address="192.168.1.1",
    )

    assert repository.add_device(device) == device
    assert repository.get_device(device.device_id) == device
    assert repository.list_devices() == [device]

    updated = repository.update_status(device.device_id, "offline")
    assert updated is not None
    assert updated.status == "offline"
    assert session.get(DeviceRow, device.device_id).status == "offline"
    assert repository.update_status(uuid4(), "offline") is None

    deleted = repository.delete_device(device.device_id)
    assert deleted == updated
    assert repository.get_device(device.device_id) is None
    assert repository.delete_device(device.device_id) is None


def test_alert_repository_methods_preserve_alert_response_fields(
    repository_session,
) -> None:
    repository, session = repository_session
    device_id = uuid4()
    alert = AlertResponse(
        device_id=device_id,
        message="Device went offline",
        timestamp=datetime.now(timezone.utc),
    )

    assert repository.save_alert(alert) == alert

    alerts = repository.list_alerts()
    assert len(alerts) == 1
    assert alerts[0].device_id == device_id
    assert alerts[0].message == alert.message
    assert alerts[0].timestamp.utcoffset().total_seconds() == 0
    assert repository.list_alerts(uuid4()) == []
    assert len(session.scalars(select(AlertRow)).all()) == 1


def test_service_duplicate_and_missing_errors_with_sqlalchemy_repository(
    repository_session,
) -> None:
    repository, session = repository_session
    service = DeviceService(repository)
    device = DeviceResponse(
        device_id=uuid4(),
        name="Unique Router",
        device_type="router",
        ip_address="192.168.1.70",
    )
    service.register(device)
    session.flush()

    with pytest.raises(DeviceAlreadyExistsError):
        service.register(device)
    with pytest.raises(DeviceNotFoundError):
        service.get_device(uuid4())
    with pytest.raises(DeviceNotFoundError):
        service.update_status(uuid4(), "offline")


def test_changes_persist_across_separate_sessions(repository_session) -> None:
    repository, session = repository_session
    device = DeviceResponse(
        device_id=uuid4(),
        name="Persistent Router",
        device_type="router",
        ip_address="192.168.1.71",
    )
    alert = AlertResponse(
        device_id=device.device_id,
        message="Device went offline",
        timestamp=datetime.now(timezone.utc),
    )

    repository.add_device(device)
    repository.update_status(device.device_id, "offline")
    repository.save_alert(alert)
    session.commit()

    with Session(session.get_bind()) as next_session:
        next_repository = SQLAlchemyDeviceRepository(next_session)
        persisted_device = next_repository.get_device(device.device_id)
        persisted_alerts = next_repository.list_alerts(device.device_id)

    assert persisted_device is not None
    assert persisted_device.status == "offline"
    assert persisted_alerts == [alert]