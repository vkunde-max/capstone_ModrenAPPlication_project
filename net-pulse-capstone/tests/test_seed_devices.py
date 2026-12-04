from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.database import Base
from app.models import DeviceCreate
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from scripts.seed_devices import DEMO_DEVICES, seed_devices


def test_seed_devices_is_idempotent_and_preserves_existing_records(
    tmp_path: Path,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'seed-test.db'}")
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    try:
        with session_factory() as session:
            repository = SQLAlchemyDeviceRepository(session)
            original_demo = repository.add_device(
                DeviceCreate(**{**DEMO_DEVICES[0], "status": "offline"})
            )
            unrelated = repository.add_device(
                DeviceCreate(
                    name="Existing unrelated device",
                    device_type="server",
                    ip_address="192.0.2.200",
                    status="offline",
                )
            )
            session.commit()

        with session_factory.begin() as session:
            assert seed_devices(session) == (14, 1)

        with session_factory.begin() as session:
            assert seed_devices(session) == (0, 15)
            devices = SQLAlchemyDeviceRepository(session).list_devices()

        assert len(devices) == 16
        preserved_demo = next(
            device for device in devices if device.device_id == original_demo.device_id
        )
        preserved_unrelated = next(
            device for device in devices if device.device_id == unrelated.device_id
        )
        assert preserved_demo.status == "offline"
        assert preserved_unrelated.name == "Existing unrelated device"
        assert preserved_unrelated.ip_address == "192.0.2.200"
    finally:
        engine.dispose()