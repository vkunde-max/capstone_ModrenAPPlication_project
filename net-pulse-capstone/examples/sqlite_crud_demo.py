from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.database import Base
from app.db.models import DeviceRow


def main() -> None:
    with TemporaryDirectory(prefix="netpulse-crud-") as temp_dir:
        database_path = Path(temp_dir) / "crud-demo.db"
        engine = create_engine(
            f"sqlite:///{database_path}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=engine)
        device_id = uuid4()

        with Session(engine) as session:
            device = DeviceRow(
                device_id=device_id,
                name="CRUD Demo Router",
                device_type="router",
                ip_address="192.0.2.90",
                status="online",
            )
            session.add(device)
            session.commit()
            print(f"CREATE: added {device.name} ({device.device_id})")

            device = session.scalar(
                select(DeviceRow).where(DeviceRow.device_id == device_id)
            )
            print(f"READ: found {device.name} with status {device.status}")

            device.status = "offline"
            session.commit()
            print(f"UPDATE: changed {device.name} status to {device.status}")

            session.delete(device)
            session.commit()
            deleted_device = session.scalar(
                select(DeviceRow).where(DeviceRow.device_id == device_id)
            )
            print(
                "DELETE: session.delete() removed the sample device from the "
                f"temporary database ({deleted_device is None})"
            )

        engine.dispose()


if __name__ == "__main__":
    main()