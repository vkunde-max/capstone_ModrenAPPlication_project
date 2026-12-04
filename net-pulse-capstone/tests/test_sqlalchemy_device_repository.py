from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.database import Base
from app.db.models import AlertRow, DeviceRow
from app.models import DeviceCreate, DeviceResponse, StatusUpdate
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


@pytest.fixture
def sql_session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(f"sqlite:///{tmp_path / 'repository-test.db'}")
    try:
        Base.metadata.create_all(bind=engine)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        yield factory
    finally:
        engine.dispose()


def test_sqlalchemy_repository_create_read_update_persists_across_sessions(
    sql_session_factory: sessionmaker[Session],
) -> None:
    with sql_session_factory() as session:
        repository = SQLAlchemyDeviceRepository(session)
        created = repository.add_device(
            DeviceCreate(
                name="Database router",
                device_type="router",
                ip_address="192.0.2.21",
            )
        )
        session.commit()

    with sql_session_factory() as session:
        repository = SQLAlchemyDeviceRepository(session)
        retrieved = repository.get_device(created.device_id)
        assert retrieved is not None
        assert retrieved.name == "Database router"
        assert repository.list_devices() == [retrieved]

        updated = repository.update_status(
            created.device_id, StatusUpdate(status="offline")
        )
        assert updated is not None
        assert updated.status == "offline"
        session.commit()

    with sql_session_factory() as session:
        persisted = SQLAlchemyDeviceRepository(session).get_device(created.device_id)
        assert persisted is not None
        assert persisted.status == "offline"


def test_sqlalchemy_service_summary_counts_persisted_devices(
    sql_session_factory: sessionmaker[Session],
) -> None:
    with sql_session_factory() as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        service.create_device(
            DeviceCreate(
                name="Online router",
                device_type="router",
                ip_address="192.0.2.22",
                status="online",
            )
        )
        service.create_device(
            DeviceCreate(
                name="Offline server",
                device_type="server",
                ip_address="192.0.2.23",
                status="offline",
            )
        )
        session.commit()

    with sql_session_factory() as session:
        summary = DeviceService(
            SQLAlchemyDeviceRepository(session)
        ).get_device_summary()

    assert summary.total_devices == 2
    assert summary.online_count == 1
    assert summary.offline_count == 1
    assert summary.device_types == ["router", "server"]


def test_sqlalchemy_service_duplicate_and_missing_device_errors(
    sql_session_factory: sessionmaker[Session],
) -> None:
    with sql_session_factory() as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        device = DeviceResponse(
            device_id=42,
            name="Registered switch",
            device_type="switch",
            ip_address="192.0.2.24",
            status="online",
        )
        service.register(device)

        with pytest.raises(DeviceAlreadyExistsError):
            service.register(device)
        with pytest.raises(DeviceNotFoundError):
            service.get_device(999)
        with pytest.raises(DeviceNotFoundError):
            service.update_status(999, StatusUpdate(status="offline"))


def test_sqlalchemy_online_to_offline_creates_one_persisted_alert(
    sql_session_factory: sessionmaker[Session],
) -> None:
    with sql_session_factory() as session:
        repository = SQLAlchemyDeviceRepository(session)
        service = DeviceService(repository)
        device = service.create_device(
            DeviceCreate(
                name="Online switch",
                device_type="switch",
                ip_address="192.0.2.25",
                status="online",
            )
        )

        updated = service.update_status(
            device.device_id, StatusUpdate(status="offline")
        )
        assert updated.status == "offline"
        assert len(repository.list_alerts()) == 1

        service.update_status(device.device_id, StatusUpdate(status="offline"))
        assert len(repository.list_alerts()) == 1
        session.commit()

    with sql_session_factory() as session:
        repository = SQLAlchemyDeviceRepository(session)
        persisted = repository.get_device(device.device_id)
        alerts = repository.list_alerts()
        assert persisted is not None
        assert persisted.status == "offline"
        assert len(alerts) == 1
        assert alerts[0].device_id == device.device_id
        assert alerts[0].message == f"Device {device.device_id} went offline."
        assert len(session.query(AlertRow).all()) == 1
        assert len(session.query(DeviceRow).all()) == 1
