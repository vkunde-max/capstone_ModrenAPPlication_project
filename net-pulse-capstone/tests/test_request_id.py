import asyncio
import json
import logging
import re

import pytest
import structlog
from starlette.requests import Request
from starlette.responses import Response

from app.dependencies import get_device_service
from app.logging_config import configure_logging
from app.main import app, request_id_middleware
from app.models import DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import DeviceAlreadyExistsError, DeviceService


async def send_request(
    path: str, request_id: str | None = None, method: str = "GET", body: bytes = b"",
    query_string: bytes = b"",
):
    headers = []
    if request_id is not None:
        headers.append((b"x-request-id", request_id.encode("latin-1")))
    if body:
        headers.append((b"content-type", b"application/json"))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query_string,
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("test", 80),
    }
    messages = []
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next(
        message for message in messages if message["type"] == "http.response.start"
    )
    response_body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    return start["status"], dict(start["headers"]), response_body


@pytest.mark.parametrize("request_id", [None, "", "bad value", "bad/value", "a" * 65, "é"])
def test_missing_or_invalid_request_id_is_replaced(request_id: str | None) -> None:
    status, headers, body = asyncio.run(send_request("/health", request_id))

    assert status == 200
    assert json.loads(body) == {"status": "ok"}
    assert re.fullmatch(rb"[0-9a-f]{32}", headers[b"x-request-id"])


@pytest.mark.parametrize("request_id", ["lab-trace-201", "A_1-z", "x" * 64])
def test_valid_request_id_is_returned(request_id: str) -> None:
    status, headers, _ = asyncio.run(send_request("/health", request_id))

    assert status == 200
    assert headers[b"x-request-id"].decode() == request_id


def test_registration_log_has_request_id(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    configure_logging()
    service = DeviceService(InMemoryDeviceRepository())
    monkeypatch.setitem(app.dependency_overrides, get_device_service, lambda: service)
    caplog.set_level(logging.INFO, logger="app")
    body = json.dumps(
        {"name": "private-name", "device_type": "router", "ip_address": "192.0.2.1"}
    ).encode()

    status, headers, response_body = asyncio.run(
        send_request("/devices", "trace-register", method="POST", body=body)
    )

    assert status == 201
    assert headers[b"x-request-id"] == b"trace-register"
    assert json.loads(response_body)["device_id"] == 1
    events = [json.loads(record.getMessage()) for record in caplog.records]
    assert len(events) == 3
    requested, event, completed = events
    assert requested["event"] == "device_registration_requested"
    assert requested["request_id"] == "trace-register"
    assert event["event"] == "device_registered"
    assert event["device_id"] == 1
    assert event["request_id"] == "trace-register"
    assert completed["event"] == "request_completed"
    assert "private-name" not in caplog.text


def test_status_transition_events_follow_alert_rule(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    configure_logging()
    repository = InMemoryDeviceRepository()
    service = DeviceService(repository)
    service.register(
        DeviceResponse(
            device_id=8,
            name="private-name",
            device_type="router",
            ip_address="192.0.2.8",
            status="online",
        )
    )
    monkeypatch.setitem(app.dependency_overrides, get_device_service, lambda: service)
    caplog.set_level(logging.INFO, logger="app")
    caplog.clear()

    async def update_status(status: str, request_id: str):
        return await send_request(
            "/devices/8/status",
            request_id,
            method="PATCH",
            body=json.dumps({"status": status}).encode(),
        )

    offline = asyncio.run(update_status("offline", "trace-offline"))
    repeated = asyncio.run(update_status("offline", "trace-repeat"))
    online = asyncio.run(update_status("online", "trace-online"))

    assert [offline[0], repeated[0], online[0]] == [200, 200, 200]
    assert [json.loads(result[2])["status"] for result in (offline, repeated, online)] == [
        "offline", "offline", "online"
    ]
    assert len(repository.list_alerts()) == 1
    events = [json.loads(record.getMessage()) for record in caplog.records]
    events = [event for event in events if event["event"] != "request_completed"]
    assert [(event["event"], event["request_id"], event["device_id"]) for event in events] == [
        ("device_status_changed", "trace-offline", 8),
        ("offline_alert_created", "trace-offline", 8),
        ("device_status_changed", "trace-online", 8),
    ]
    assert "private-name" not in caplog.text


def test_completion_uses_route_template_and_excludes_query(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    configure_logging()
    repository = InMemoryDeviceRepository()
    service = DeviceService(repository)
    service.register(
        DeviceResponse(
            device_id=8, name="Router", device_type="router", ip_address="192.0.2.8"
        )
    )
    monkeypatch.setitem(app.dependency_overrides, get_device_service, lambda: service)
    caplog.set_level(logging.INFO, logger="app")
    caplog.clear()

    result = asyncio.run(
        send_request("/devices/8", "trace-get", query_string=b"token=query-secret")
    )

    assert result[0] == 200
    events = [json.loads(record.getMessage()) for record in caplog.records]
    assert len(events) == 1
    event = events[0]
    assert event["event"] == "request_completed"
    assert event["request_id"] == "trace-get"
    assert event["method"] == "GET"
    assert event["path"] == "/devices/{device_id}"
    assert event["status_code"] == 200
    assert isinstance(event["duration_ms"], (int, float)) and event["duration_ms"] >= 0
    assert "query-secret" not in caplog.text


def test_unknown_route_completion_uses_path_without_query(
    caplog: pytest.LogCaptureFixture,
) -> None:
    configure_logging()
    caplog.set_level(logging.INFO, logger="app")

    status, _, _ = asyncio.run(
        send_request("/unknown", "trace-unknown", query_string=b"token=query-secret")
    )

    assert status == 404
    events = [json.loads(record.getMessage()) for record in caplog.records]
    assert len(events) == 1
    assert events[0]["event"] == "request_completed"
    assert events[0]["path"] == "/unknown"
    assert events[0]["status_code"] == 404
    assert "query-secret" not in caplog.text


def test_validation_error_has_one_completion_without_payload(
    caplog: pytest.LogCaptureFixture,
) -> None:
    configure_logging()
    caplog.set_level(logging.INFO, logger="app")
    body = b'{"status":"payload-secret"}'

    status, _, _ = asyncio.run(
        send_request("/devices/8/status", "trace-invalid", "PATCH", body)
    )

    assert status == 422
    events = [json.loads(record.getMessage()) for record in caplog.records]
    assert len(events) == 1
    assert events[0]["event"] == "request_completed"
    assert events[0]["path"] == "/devices/{device_id}/status"
    assert events[0]["status_code"] == 422
    assert "payload-secret" not in caplog.text


def test_duration_uses_perf_counter(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    configure_logging()
    caplog.set_level(logging.INFO, logger="app")
    times = iter((12.0, 12.125))
    monkeypatch.setattr("app.main.time.perf_counter", lambda: next(times))

    async def run_middleware():
        request = Request(
            {"type": "http", "method": "GET", "path": "/health", "headers": []}
        )

        async def call_next(_request):
            return Response(status_code=204)

        return await request_id_middleware(request, call_next)

    assert asyncio.run(run_middleware()).status_code == 204
    event = json.loads(caplog.records[0].getMessage())
    assert event["event"] == "request_completed"
    assert event["duration_ms"] == 125.0
    assert event["status_code"] == 204


@pytest.mark.parametrize("conflict", [False, True])
def test_domain_errors_have_one_warning_and_completion(
    conflict: bool, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    configure_logging()
    service = DeviceService(InMemoryDeviceRepository())
    if conflict:
        def fail_registration(_data):
            raise DeviceAlreadyExistsError("Device 42 is already registered", device_id=42)

        monkeypatch.setattr(service, "create_device", fail_registration)
    monkeypatch.setitem(app.dependency_overrides, get_device_service, lambda: service)
    caplog.set_level(logging.INFO, logger="app")
    if conflict:
        body = b'{"name":"private-name","device_type":"router","ip_address":"192.0.2.1"}'
        result = asyncio.run(send_request("/devices", "trace-error", "POST", body))
        expected_status, expected_id, expected_type = 409, 42, "DeviceAlreadyExistsError"
        expected_detail = "Device 42 is already registered"
    else:
        result = asyncio.run(send_request("/devices/999", "trace-error"))
        expected_status, expected_id, expected_type = 404, 999, "DeviceNotFoundError"
        expected_detail = "Device 999 was not found"

    assert result[0] == expected_status
    assert json.loads(result[2]) == {"detail": expected_detail}
    events = [json.loads(record.getMessage()) for record in caplog.records]
    warnings = [event for event in events if event["level"] == "warning"]
    completions = [event for event in events if event["event"] == "request_completed"]
    assert len(warnings) == len(completions) == 1
    assert warnings[0]["error_type"] == expected_type
    assert warnings[0]["device_id"] == expected_id
    assert warnings[0]["request_id"] == completions[0]["request_id"] == "trace-error"
    assert completions[0]["status_code"] == expected_status
    assert "private-name" not in caplog.text


def test_unexpected_error_logs_sanitized_trace_and_one_completion(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    configure_logging()
    service = DeviceService(InMemoryDeviceRepository())

    def fail_get(_device_id):
        raise RuntimeError("password=super-secret sqlite://user:password@host/db")

    monkeypatch.setattr(service, "get", fail_get)
    monkeypatch.setitem(app.dependency_overrides, get_device_service, lambda: service)
    caplog.set_level(logging.INFO, logger="app")

    with pytest.raises(RuntimeError):
        asyncio.run(
            send_request("/devices/123", "trace-crash", query_string=b"token=query-secret")
        )

    events = [json.loads(record.getMessage()) for record in caplog.records]
    failures = [event for event in events if event["event"] == "request_failed"]
    completions = [event for event in events if event["event"] == "request_completed"]
    assert len(failures) == len(completions) == 1
    assert failures[0]["level"] == "error"
    assert failures[0]["error_type"] == "RuntimeError"
    assert failures[0]["request_id"] == "trace-crash"
    assert any(frame["function"] == "fail_get" for frame in failures[0]["stack_trace"])
    assert completions[0]["path"] == "/devices/{device_id}"
    assert completions[0]["status_code"] == 500
    assert completions[0]["request_id"] == "trace-crash"
    assert "super-secret" not in caplog.text
    assert "sqlite://" not in caplog.text
    assert "query-secret" not in caplog.text


def test_concurrent_requests_log_their_own_request_ids(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    configure_logging()
    service = DeviceService(InMemoryDeviceRepository())
    monkeypatch.setitem(app.dependency_overrides, get_device_service, lambda: service)
    caplog.set_level(logging.WARNING, logger="app")

    async def run_requests():
        return await asyncio.gather(
            send_request("/devices/998", "trace-998"),
            send_request("/devices/999", "bad header"),
        )

    results = asyncio.run(run_requests())
    assert [result[0] for result in results] == [404, 404]
    assert json.loads(results[0][2]) == {"detail": "Device 998 was not found"}
    assert json.loads(results[1][2]) == {"detail": "Device 999 was not found"}
    events = [json.loads(record.getMessage()) for record in caplog.records]
    events = {event["device_id"]: event for event in events}
    assert all(event["event"] == "device_request_failed" for event in events.values())
    assert all(event["error_type"] == "DeviceNotFoundError" for event in events.values())
    assert events[998]["request_id"] == "trace-998"
    generated_id = results[1][1][b"x-request-id"].decode()
    assert re.fullmatch(r"[0-9a-f]{32}", generated_id)
    assert events[999]["request_id"] == generated_id
    assert "bad header" not in caplog.text


@pytest.mark.parametrize("fail", [False, True])
def test_context_is_cleared_on_success_and_failure(fail: bool) -> None:
    async def run_middleware():
        structlog.contextvars.bind_contextvars(stale="old")
        request = Request(
            {
                "type": "http", "method": "GET", "path": "/health",
                "headers": [(b"x-request-id", b"trace-1")],
            }
        )

        async def call_next(_request):
            assert structlog.contextvars.get_contextvars() == {"request_id": "trace-1"}
            if fail:
                raise RuntimeError("request failed")
            return Response()

        if fail:
            with pytest.raises(RuntimeError, match="request failed"):
                await request_id_middleware(request, call_next)
        else:
            response = await request_id_middleware(request, call_next)
            assert response.headers["X-Request-ID"] == "trace-1"
        assert structlog.contextvars.get_contextvars() == {}

    asyncio.run(run_middleware())