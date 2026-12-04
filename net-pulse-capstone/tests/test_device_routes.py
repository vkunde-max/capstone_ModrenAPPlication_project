import asyncio
import json
import logging
import re
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
import structlog
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

import app.main as app_main
from app import events
from app.db import database
from app.db.database import Base, get_session
from app.db.models import AlertRow, DeviceRow
from app.dependencies import get_device_service
from app.models import DeviceCreate
from app.routes.devices import create_device, get_device, probe_device
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceAlreadyExistsError, DeviceNotFoundError, DeviceService
from app.services.probe import simulate_device_probe


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def client(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Iterator[TestClient]:
    monkeypatch.setattr(app_main, "engine", session_factory.kw["bind"])

    def reject_production_connection(*_args, **_kwargs):
        raise AssertionError("TestClient must not connect to the production database")

    monkeypatch.setattr(database.engine, "connect", reject_production_connection)

    def override_get_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    logger = logging.getLogger("app")
    handler = logging.StreamHandler(sys.__stderr__)
    monkeypatch.setattr(logger, "handlers", [handler])
    monkeypatch.setattr(logger, "propagate", False)
    app_main.app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(app_main.app) as test_client:
            yield test_client
    finally:
        app_main.app.dependency_overrides.clear()
        handler.close()


@pytest.mark.parametrize("request_id", [None, "trace-123", "bad value", "a" * 65])
def test_client_request_id_and_rendered_json(
    client: TestClient, capfd: pytest.CaptureFixture[str], request_id: str | None
) -> None:
    headers = {} if request_id is None else {"X-Request-ID": request_id}
    response = client.get("/devices/999999", headers=headers)

    assert response.status_code == 404
    assert response.json() == {"detail": "Device 999999 was not found"}
    response_id = response.headers["X-Request-ID"]
    if request_id == "trace-123":
        assert response_id == request_id
    else:
        assert re.fullmatch(r"[0-9a-f]{32}", response_id)
    events = [json.loads(line) for line in capfd.readouterr().err.splitlines()]
    assert [event["event"] for event in events] == [
        "device_request_failed", "request_completed"
    ]
    assert [event["level"] for event in events] == ["warning", "info"]
    for event in events:
        assert event["request_id"] == response_id
        assert datetime.fromisoformat(event["timestamp"]).utcoffset().total_seconds() == 0


def test_client_redaction_uses_rendered_json(
    client: TestClient, capfd: pytest.CaptureFixture[str]
) -> None:
    structlog.get_logger("app.test").info(
        "redaction_demo", token="DEMO-DO-NOT-USE", device_id="RTR-TEST"
    )

    output = capfd.readouterr().err
    event = json.loads(output)
    assert event["token"] == "***"
    assert event["device_id"] == "RTR-TEST"
    assert "DEMO-DO-NOT-USE" not in output


def test_client_persists_one_alert_for_online_to_offline(
    client: TestClient, session_factory: sessionmaker[Session],
    capfd: pytest.CaptureFixture[str],
) -> None:
    created = client.post(
        "/devices",
        headers={"X-Request-ID": "trace-register"},
        json={
            "name": "Test router", "device_type": "router",
            "ip_address": "192.0.2.21", "status": "online",
        },
    )
    assert created.status_code == 201
    device = created.json()
    assert set(device) == {"device_id", "name", "device_type", "ip_address", "status"}
    device_id = device["device_id"]

    for request_id in ("trace-offline", "trace-repeat"):
        response = client.patch(
            f"/devices/{device_id}/status",
            headers={"X-Request-ID": request_id},
            json={"status": "offline"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "offline"

    alerts = client.get("/alerts")
    assert alerts.status_code == 200
    assert len(alerts.json()) == 1
    assert set(alerts.json()[0]) == {"device_id", "message", "timestamp"}
    assert alerts.json()[0]["device_id"] == device_id
    with session_factory() as session:
        stored_device = session.get(DeviceRow, device_id)
        stored_alerts = session.scalars(select(AlertRow)).all()
        assert stored_device is not None and stored_device.status == "offline"
        assert len(stored_alerts) == 1 and stored_alerts[0].device_id == device_id

    log_events = [json.loads(line) for line in capfd.readouterr().err.splitlines()]
    registration = [event for event in log_events if event["event"] == "device_registered"]
    transitions = [event for event in log_events if event["event"] == "device_status_changed"]
    created_alerts = [event for event in log_events if event["event"] == "offline_alert_created"]
    assert len(registration) == len(transitions) == len(created_alerts) == 1
    assert registration[0]["request_id"] == "trace-register"
    assert transitions[0]["request_id"] == created_alerts[0]["request_id"] == "trace-offline"
    assert transitions[0]["device_id"] == created_alerts[0]["device_id"] == device_id


def test_client_rolls_back_status_and_alert_on_failure(
    client: TestClient, session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = client.post(
        "/devices",
        json={"name": "Test router", "device_type": "router", "ip_address": "192.0.2.22"},
    )
    device_id = created.json()["device_id"]
    save_alert = events.create_offline_alert

    def fail_after_alert(repository, alert_device_id):
        save_alert(repository, alert_device_id)
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(events, "create_offline_alert", fail_after_alert)
    with pytest.raises(RuntimeError, match="simulated failure"):
        client.patch(f"/devices/{device_id}/status", json={"status": "offline"})

    with session_factory() as session:
        stored_device = session.get(DeviceRow, device_id)
        assert stored_device is not None and stored_device.status == "online"
        assert session.scalars(select(AlertRow)).all() == []


def test_client_conflict_mapping_is_unchanged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_registration(_service, _data):
        raise DeviceAlreadyExistsError("Device 42 is already registered", device_id=42)

    monkeypatch.setattr(DeviceService, "create_device", fail_registration)
    response = client.post(
        "/devices",
        json={"name": "Test router", "device_type": "router", "ip_address": "192.0.2.23"},
    )
    assert response.status_code == 409
    assert response.json() == {"detail": "Device 42 is already registered"}


def test_post_devices_persists_registration_and_rejects_duplicate(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    payload = {
        "name": "Registered router",
        "device_type": "router",
        "ip_address": "192.0.2.31",
    }
    created = client.post("/devices", headers={"X-Request-ID": "trace-create"}, json=payload)

    assert created.status_code == 201
    assert created.headers["X-Request-ID"] == "trace-create"
    assert created.json()["name"] == payload["name"]
    assert created.json()["status"] == "online"
    with session_factory() as session:
        stored = session.get(DeviceRow, created.json()["device_id"])
        assert stored is not None
        assert stored.name == payload["name"]
        assert stored.ip_address == payload["ip_address"]

    duplicate = client.post(
        "/devices",
        json={**payload, "name": "Another router"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json() == {
        "detail": "A device with this name or IP address is already registered "
        f"(device ID {created.json()['device_id']})"
    }
    with session_factory() as session:
        assert session.query(DeviceRow).count() == 1


@pytest.mark.parametrize(
    ("payload", "error_field"),
    [
        ({"name": "   ", "device_type": "router", "ip_address": "192.0.2.33"}, "name"),
        ({"name": "Valid name", "device_type": "access-point", "ip_address": "192.0.2.34"}, "device_type"),
        ({"name": "Valid name", "device_type": "server", "ip_address": "not-an-ip"}, "ip_address"),
    ],
)
def test_post_devices_rejects_invalid_registration_fields(
    client: TestClient, payload: dict[str, str], error_field: str
) -> None:
    response = client.post("/devices", json=payload)

    assert response.status_code == 422
    assert error_field in str(response.json()["detail"])


def test_device_data_is_available_across_requests(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        created = create_device(
            DeviceCreate(
                name="Request-persistent router",
                device_type="router",
                ip_address="192.0.2.10",
            ),
            get_device_service(session),
        )
        session.commit()

    with session_factory() as session:
        retrieved = get_device(created.device_id, get_device_service(session))

    assert retrieved.name == "Request-persistent router"


def test_simulated_probe_returns_deterministic_result() -> None:
    result = asyncio.run(simulate_device_probe("42"))

    assert result == {"device_id": "42", "reachable": True, "simulated": True}


def test_probe_requires_an_existing_device(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        with pytest.raises(DeviceNotFoundError):
            asyncio.run(probe_device(999999, get_device_service(session)))


def test_probe_does_not_change_device_status_or_alerts(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        device_service = get_device_service(session)
        repository = SQLAlchemyDeviceRepository(session)
        device = device_service.create_device(
            DeviceCreate(
                name="Probe target",
                device_type="server",
                ip_address="192.0.2.11",
                status="online",
            )
        )
        alerts_before = repository.list_alerts()

        result = asyncio.run(probe_device(device.device_id, device_service))

        assert result.device_id == str(device.device_id)
        assert device_service.get_device(device.device_id).status == "online"
        assert repository.list_alerts() == alerts_before


def test_database_dependency_commits_success_and_rolls_back_exceptions(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db import database

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    session_generator = database.get_session()
    session = next(session_generator)
    session.add(
        DeviceRow(
            name="Committed device",
            device_type="server",
            ip_address="192.0.2.12",
            status="online",
        )
    )
    with pytest.raises(StopIteration):
        next(session_generator)

    with session_factory() as verify_session:
        assert verify_session.query(DeviceRow).count() == 1

    failed_generator = database.get_session()
    failed_session = next(failed_generator)
    failed_session.add(
        DeviceRow(
            name="Rolled back device",
            device_type="server",
            ip_address="192.0.2.13",
            status="online",
        )
    )
    with pytest.raises(RuntimeError, match="request failed"):
        failed_generator.throw(RuntimeError("request failed"))

    with session_factory() as verify_session:
        assert verify_session.query(DeviceRow).count() == 1


def test_offline_transition_rolls_back_device_and_alert_together(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db import database
    from app.models import StatusUpdate
    from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository

    with session_factory() as seed_session:
        device = DeviceRow(
            name="Rollback target",
            device_type="server",
            ip_address="192.0.2.14",
            status="online",
        )
        seed_session.add(device)
        seed_session.commit()
        device_id = device.device_id

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    session_generator = database.get_session()
    session = next(session_generator)
    device_service = get_device_service(session)
    device_service.update_status(device_id, StatusUpdate(status="offline"))

    assert device_service.get_device(device_id).status == "offline"
    assert len(SQLAlchemyDeviceRepository(session).list_alerts()) == 1

    with pytest.raises(RuntimeError, match="request failed after staging alert"):
        session_generator.throw(RuntimeError("request failed after staging alert"))

    with session_factory() as verify_session:
        persisted_device = verify_session.get(DeviceRow, device_id)
        assert persisted_device is not None
        assert persisted_device.status == "online"
        assert SQLAlchemyDeviceRepository(verify_session).list_alerts() == []


def test_sqlalchemy_alert_storage_maps_alert_fields(
    session_factory: sessionmaker[Session],
) -> None:
    from datetime import datetime, timezone

    from app.models import AlertResponse

    with session_factory() as session:
        repository = SQLAlchemyDeviceRepository(session)
        alert = AlertResponse(
            device_id=1,
            message="Device 1 went offline.",
            timestamp=datetime.now(timezone.utc),
        )
        repository.save_alert(alert)
        session.commit()

    with session_factory() as session:
        stored = SQLAlchemyDeviceRepository(session).list_alerts()
        assert stored == [alert]


def test_list_devices_filters_search_and_paginates(client: TestClient) -> None:
    devices = [
        {"name": "Core Router", "device_type": "router", "ip_address": "192.0.2.31", "status": "online"},
        {"name": "Floor Switch", "device_type": "switch", "ip_address": "192.0.2.32", "status": "offline"},
        {"name": "Backup Server", "device_type": "server", "ip_address": "192.0.2.33", "status": "offline"},
    ]
    created = [client.post("/devices", json=device).json() for device in devices]

    response = client.get("/devices", headers={"X-Request-ID": "devices-list-test"})
    assert response.status_code == 200
    assert [device["device_id"] for device in response.json()] == [
        device["device_id"] for device in created
    ]
    assert response.headers["X-Request-ID"] == "devices-list-test"
    assert [device["name"] for device in client.get("/devices?status=offline").json()] == [
        "Floor Switch", "Backup Server"
    ]
    assert [device["name"] for device in client.get("/devices?status=online").json()] == [
        "Core Router"
    ]
    assert [device["name"] for device in client.get("/devices?device_type=server").json()] == [
        "Backup Server"
    ]
    for device_type, expected_name in (
        ("router", "Core Router"),
        ("switch", "Floor Switch"),
        ("server", "Backup Server"),
    ):
        response = client.get(f"/devices?device_type={device_type}")
        assert [device["name"] for device in response.json()] == [expected_name]
    assert [device["name"] for device in client.get("/devices?search=CORE").json()] == [
        "Core Router"
    ]
    assert [device["name"] for device in client.get("/devices?search=192.0.2.32").json()] == [
        "Floor Switch"
    ]
    combined = client.get(
        "/devices?search=BACKUP&status=offline&device_type=server"
    )
    assert [device["name"] for device in combined.json()] == ["Backup Server"]
    assert client.get("/devices?search=not-present").json() == []
    assert [device["device_id"] for device in client.get("/devices?limit=1&offset=1").json()] == [
        created[1]["device_id"]
    ]


def test_list_devices_offset_without_limit_uses_default_page_size(
    client: TestClient,
) -> None:
    for index in range(22):
        response = client.post(
            "/devices",
            json={
                "name": f"Device {index:02d}",
                "device_type": "server",
                "ip_address": f"192.0.2.{index + 1}",
            },
        )
        assert response.status_code == 201

    assert len(client.get("/devices").json()) == 22
    assert len(client.get("/devices?offset=1").json()) == 20


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1"])
def test_list_devices_rejects_invalid_pagination(
    client: TestClient, query: str
) -> None:
    response = client.get(f"/devices?{query}")
    assert response.status_code == 422