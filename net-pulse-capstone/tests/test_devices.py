import json
import logging
from collections.abc import Generator
from uuid import UUID

from fastapi.testclient import TestClient
import pytest
import structlog
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.database import Base, get_session
from app.events import DeviceCreated, EventBus
from app.logging_config import configure_logging
from app.main import create_app
from app.services.device_service import DeviceAlreadyExistsError, DeviceService


@pytest.fixture
def client(tmp_path) -> Generator[TestClient, None, None]:
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'api-test.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=test_engine)
    test_session_factory = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    def override_get_session() -> Generator[Session, None, None]:
        session = test_session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app = create_app(database_engine=test_engine)
    app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(app, raise_server_exceptions=False) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


def test_device_lifecycle_and_events(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    published_events: list[object] = []
    monkeypatch.setattr(
        EventBus, "publish", lambda _event_bus, event: published_events.append(event)
    )

    created = client.post(
        "/devices",
        json={
            "name": "Sensor",
            "device_type": "server",
            "ip_address": "192.168.1.10",
        },
    )
    assert created.status_code == 201
    device = created.json()

    assert client.get("/devices").json() == [device]
    assert device["status"] == "online"
    assert client.get(f"/devices/{device['device_id']}").json() == device
    assert isinstance(published_events[0], DeviceCreated)
    assert str(published_events[0].device_id) == device["device_id"]


def test_registration_and_missing_device_emit_structured_events(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.device_service")
    registration_request_id = "lab-trace-create"
    get_request_id = "lab-trace-get"
    patch_request_id = "lab-trace-patch"
    created = client.post(
        "/devices",
        json={
            "name": "Logging Router",
            "device_type": "router",
            "ip_address": "192.168.1.50",
        },
        headers={"X-Request-ID": registration_request_id},
    )
    missing_id = "00000000-0000-0000-0000-000000000001"
    missing = client.get(
        f"/devices/{missing_id}", headers={"X-Request-ID": get_request_id}
    )
    missing_update = client.patch(
        f"/devices/{missing_id}/status",
        json={"status": "offline"},
        headers={"X-Request-ID": patch_request_id},
    )

    assert created.status_code == 201
    assert created.headers["X-Request-ID"] == registration_request_id
    assert missing.status_code == 404
    assert missing.headers["X-Request-ID"] == get_request_id
    assert missing.json() == {"detail": f"Device {missing_id} not found"}
    assert missing_update.status_code == 404
    assert missing_update.headers["X-Request-ID"] == patch_request_id
    assert missing_update.json() == {"detail": f"Device {missing_id} not found"}

    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "app.services.device_service"
    ]
    assert len(events) == 1
    assert events[0]["event"] == "device_registered"
    assert events[0]["level"] == "info"
    assert events[0]["device_id"] == created.json()["device_id"]
    assert events[0]["request_id"] == registration_request_id


def test_invalid_request_id_is_replaced_with_generated_id(client: TestClient) -> None:
    echoed = client.get("/health", headers={"X-Request-ID": "lab-trace-101"})
    generated = client.get("/health")
    replaced = client.get("/health", headers={"X-Request-ID": "unsafe value"})

    assert echoed.status_code == 200
    assert echoed.headers["X-Request-ID"] == "lab-trace-101"
    assert generated.status_code == 200
    assert len(generated.headers["X-Request-ID"]) == 32
    UUID(hex=generated.headers["X-Request-ID"])
    assert replaced.status_code == 200
    assert replaced.headers["X-Request-ID"] != "unsafe value"
    assert replaced.headers["X-Request-ID"] != echoed.headers["X-Request-ID"]
    assert len(replaced.headers["X-Request-ID"]) == 32
    UUID(hex=replaced.headers["X-Request-ID"])


def test_domain_error_and_request_completion_are_logged_safely(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    missing_id = "00000000-0000-0000-0000-000000000001"
    request_id = "lab-trace-301"
    response = client.get(
        f"/devices/{missing_id}?trace=DEMO-QUERY-NOT-LOGGED",
        headers={"X-Request-ID": request_id},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": f"Device {missing_id} not found"}
    assert response.headers["X-Request-ID"] == request_id

    log_messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.main"
    ]
    events = [json.loads(message) for message in log_messages]
    warnings = [event for event in events if event["level"] == "warning"]
    completions = [event for event in events if event["event"] == "request_completed"]

    assert len(warnings) == 1
    assert warnings[0]["event"] == "device_not_found"
    assert warnings[0]["error_type"] == "DeviceNotFoundError"
    assert warnings[0]["device_id"] == missing_id
    assert warnings[0]["request_id"] == request_id
    assert warnings[0]["timestamp"]
    assert warnings[0]["level"] == "warning"
    assert len(completions) == 1
    assert completions[0]["request_id"] == request_id
    assert completions[0]["method"] == "GET"
    assert completions[0]["path"] == "/devices/{device_id}"
    assert completions[0]["status_code"] == 404
    assert completions[0]["duration_ms"] >= 0
    assert completions[0]["timestamp"]
    assert completions[0]["level"] == "info"
    assert all("DEMO-QUERY-NOT-LOGGED" not in message for message in log_messages)


def test_unexpected_errors_log_traceback_and_one_completion(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.INFO)

    def fail_get_device(_service: DeviceService, _device_id: UUID):
        raise RuntimeError("controlled test failure")

    monkeypatch.setattr(DeviceService, "get_device", fail_get_device)
    response = client.get(
        "/devices/00000000-0000-0000-0000-000000000001",
        headers={"X-Request-ID": "lab-trace-error"},
    )

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["X-Request-ID"] == "lab-trace-error"

    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "app.main"
    ]
    errors = [event for event in events if event["event"] == "request_unexpected_exception"]
    completions = [event for event in events if event["event"] == "request_completed"]

    assert len(errors) == 1
    assert errors[0]["error_type"]
    assert "Traceback" in errors[0]["exception"]
    assert "error" not in errors[0]
    assert len(completions) == 1
    assert completions[0]["request_id"] == "lab-trace-error"
    assert completions[0]["status_code"] == 500


def test_workflow_events_share_request_ids(client: TestClient, caplog) -> None:
    caplog.set_level(logging.INFO)
    registration_request_id = "lab-trace-register"
    status_request_id = "lab-trace-status"
    created = client.post(
        "/devices",
        json={
            "name": "Trace Router",
            "device_type": "router",
            "ip_address": "192.168.1.60",
        },
        headers={"X-Request-ID": registration_request_id},
    )
    device_id = created.json()["device_id"]
    updated = client.patch(
        f"/devices/{device_id}/status",
        json={"status": "offline"},
        headers={"X-Request-ID": status_request_id},
    )

    assert created.status_code == 201
    assert updated.status_code == 200
    workflow_events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name in {"app.routes.devices", "app.services.device_service"}
    ]
    assert [event["event"] for event in workflow_events] == [
        "device_registration_requested",
        "device_registered",
        "device_status_changed",
        "offline_alert_created",
    ]
    assert [event["request_id"] for event in workflow_events] == [
        registration_request_id,
        registration_request_id,
        status_request_id,
        status_request_id,
    ]
    assert all(event["timestamp"] for event in workflow_events)
    assert all(event["level"] == "info" for event in workflow_events)


def test_device_summary_returns_counts_and_sorted_unique_types(
    client: TestClient,
) -> None:
    client.post(
        "/devices",
        json={"name": "Router", "device_type": "router", "ip_address": "192.168.1.1"},
    )
    client.post(
        "/devices",
        json={
            "name": "Switch",
            "device_type": "switch",
            "ip_address": "192.168.1.2",
            "status": "offline",
        },
    )
    client.post(
        "/devices",
        json={"name": "Server", "device_type": "server", "ip_address": "192.168.1.3"},
    )

    response = client.get("/devices/summary")

    assert response.status_code == 200
    assert response.json() == {
        "total_devices": 3,
        "online_count": 2,
        "offline_count": 1,
        "device_types": ["router", "server", "switch"],
    }


def test_probe_is_simulated_and_does_not_change_device_or_alerts(
    client: TestClient,
) -> None:
    created = client.post(
        "/devices",
        json={
            "name": "Sensor",
            "device_type": "server",
            "ip_address": "192.168.1.10",
        },
    )
    device_id = created.json()["device_id"]
    alerts_before = client.get("/alerts").json()

    response = client.get(f"/devices/{device_id}/probe")

    assert response.status_code == 200
    assert response.json() == {
        "device_id": device_id,
        "reachable": True,
        "simulated": True,
    }
    assert client.get(f"/devices/{device_id}").json()["status"] == "online"
    assert client.get("/alerts").json() == alerts_before


def test_probe_returns_404_for_missing_device(client: TestClient) -> None:
    response = client.get(
        "/devices/00000000-0000-0000-0000-000000000001/probe"
    )

    assert response.status_code == 404


def test_repeated_offline_updates_persist_only_one_alert(
    client: TestClient,
) -> None:
    created = client.post(
        "/devices",
        json={
            "name": "Alert Router",
            "device_type": "router",
            "ip_address": "192.168.1.40",
        },
    )
    device_id = created.json()["device_id"]

    updated = client.patch(
        f"/devices/{device_id}/status", json={"status": "offline"}
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "offline"

    alerts_after_transition = client.get("/alerts").json()
    assert len(alerts_after_transition) == 1
    assert alerts_after_transition[0]["device_id"] == device_id

    repeated_update = client.patch(
        f"/devices/{device_id}/status", json={"status": "offline"}
    )
    assert repeated_update.status_code == 200
    assert repeated_update.json()["status"] == "offline"
    assert client.get("/alerts").json() == alerts_after_transition


def test_missing_device_returns_404(client: TestClient) -> None:
    response = client.get("/devices/00000000-0000-0000-0000-000000000001")

    assert response.status_code == 404
    assert response.json() == {"detail": "Device 00000000-0000-0000-0000-000000000001 not found"}


def test_duplicate_device_error_returns_409(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.INFO)
    duplicate_id = UUID("00000000-0000-0000-0000-000000000002")

    def raise_duplicate(_service: DeviceService, payload: object) -> None:
        raise DeviceAlreadyExistsError("Device already exists", device_id=duplicate_id)

    monkeypatch.setattr(DeviceService, "register", raise_duplicate)
    response = client.post(
        "/devices",
        json={
            "name": "Sensor",
            "device_type": "server",
            "ip_address": "192.168.1.10",
        },
        headers={"X-Request-ID": "lab-trace-409"},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Device already exists"}
    warning_events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "app.main"
        and record.levelno == logging.WARNING
    ]
    assert len(warning_events) == 1
    assert warning_events[0]["event"] == "device_already_exists"
    assert warning_events[0]["error_type"] == "DeviceAlreadyExistsError"
    assert warning_events[0]["device_id"] == str(duplicate_id)
    assert warning_events[0]["request_id"] == "lab-trace-409"


def test_invalid_device_payload_returns_422(client: TestClient) -> None:
    response = client.post(
        "/devices",
        json={
            "name": "Sensor",
            "device_type": "router",
            "ip_address": "not-an-ip",
        },
    )

    assert response.status_code == 422


def test_redaction_masks_sensitive_fields_in_json(
    caplog: pytest.LogCaptureFixture,
) -> None:
    configure_logging()
    logger_name = "tests.logging_redaction"
    caplog.set_level(logging.INFO, logger=logger_name)

    structlog.get_logger(logger_name).info(
        "redaction_demo",
        token="DEMO-DO-NOT-USE",
        API_KEY="DEMO-KEY-DO-NOT-USE",
        device_id="RTRTEST",
    )

    records = [record for record in caplog.records if record.name == logger_name]
    assert len(records) == 1
    event = json.loads(records[0].getMessage())
    assert event["token"] == "***"
    assert event["API_KEY"] == "***"
    assert event["device_id"] == "RTRTEST"
    assert "DEMO-DO-NOT-USE" not in records[0].getMessage()
