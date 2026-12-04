import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

project_root = str(Path(__file__).resolve().parents[1])
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from app.db.database import Base
from app.db.models import DeviceRow


def main() -> None:
    with TemporaryDirectory() as temporary_directory:
        database_path = Path(temporary_directory) / "sqlite-crud-demo.db"
        engine = create_engine(f"sqlite:///{database_path}")
        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(bind=engine)

        with SessionLocal() as session:
            device = DeviceRow(
                name="Demo router",
                device_type="router",
                ip_address="192.0.2.50",
                status="online",
            )
            session.add(device)
            session.commit()
            device_id = device.device_id
        print(f"Create: inserted Demo router as device {device_id} with session.add().")

        with SessionLocal() as session:
            device = session.scalar(
                select(DeviceRow).where(DeviceRow.device_id == device_id)
            )
            assert device is not None
            print(f"Read: selected {device.name} with status {device.status}.")

        with SessionLocal() as session:
            device = session.scalar(
                select(DeviceRow).where(DeviceRow.device_id == device_id)
            )
            assert device is not None
            device.status = "offline"
            session.commit()
            print(f"Update: changed device {device_id} status to {device.status}.")

        with SessionLocal() as session:
            device = session.scalar(
                select(DeviceRow).where(DeviceRow.device_id == device_id)
            )
            assert device is not None
            session.delete(device)
            session.commit()
            print(f"Delete: removed device {device_id} with session.delete().")

        with SessionLocal() as session:
            assert session.scalar(
                select(DeviceRow).where(DeviceRow.device_id == device_id)
            ) is None
            print("Read after Delete: the sample device no longer exists.")

        engine.dispose()


if __name__ == "__main__":
    main()