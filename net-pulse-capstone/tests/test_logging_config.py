import json
import logging
import subprocess
import sys
from unittest.mock import patch

import pytest
import structlog

from app.logging_config import configure_logging


@pytest.mark.parametrize("root_has_handler", [False, True])
def test_logging_configuration_is_idempotent_and_preserves_handlers(
    root_has_handler: bool,
) -> None:
    app_logger = logging.Logger("app")
    root_logger = logging.Logger("root")
    root_handler = logging.NullHandler()
    if root_has_handler:
        root_logger.addHandler(root_handler)
    uvicorn_logger = logging.getLogger("uvicorn")
    uvicorn_handlers = list(uvicorn_logger.handlers)

    with patch("app.logging_config.logging.getLogger") as get_logger:
        get_logger.side_effect = lambda name=None: app_logger if name == "app" else root_logger
        configure_logging()
        configure_logging()

    assert app_logger.level == logging.INFO
    assert len(app_logger.handlers) == (0 if root_has_handler else 1)
    assert root_logger.handlers == ([root_handler] if root_has_handler else [])
    assert uvicorn_logger.handlers == uvicorn_handlers
    for handler in app_logger.handlers:
        handler.close()


def test_context_variables_are_merged_into_json(caplog: pytest.LogCaptureFixture) -> None:
    configure_logging()
    caplog.set_level(logging.INFO, logger="app.test")
    tokens = structlog.contextvars.bind_contextvars(
        request_id="trace-123", TOKEN="DEMO-DO-NOT-USE"
    )
    try:
        structlog.get_logger("app.test").info("device_registered", device_id=42)
    finally:
        structlog.contextvars.reset_contextvars(**tokens)

    assert len(caplog.records) == 1
    event = json.loads(caplog.records[0].getMessage())
    assert event["request_id"] == "trace-123"
    assert event["TOKEN"] == "***"
    assert event["event"] == "device_registered"
    assert event["level"] == "info"
    assert event["device_id"] == 42
    assert "DEMO-DO-NOT-USE" not in caplog.text


def test_repeated_configuration_emits_one_json_line() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.logging_config import configure_logging; "
            "import structlog; "
            "configure_logging(); configure_logging(); "
            "structlog.get_logger('app.test').info('device_registered', device_id=42)",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    lines = result.stderr.splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])
    assert set(event) == {"event", "level", "timestamp", "device_id"}
    assert event["event"] == "device_registered"
    assert event["level"] == "info"
    assert event["device_id"] == 42


def test_sensitive_fields_are_redacted_in_isolated_json_output() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.logging_config import configure_logging; "
            "import structlog; "
            "configure_logging(); "
            "structlog.get_logger('app.test').info('redaction_demo', "
            "token='DEMO-DO-NOT-USE', device_id='RTR-TEST', "
            "Password='fake-password', API_KEY='fake-key', "
            "Authorization='fake-auth', SeCrEt='fake-secret', token_hint='safe')",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    lines = result.stderr.splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])
    for field in ("token", "Password", "API_KEY", "Authorization", "SeCrEt"):
        assert event[field] == "***"
    assert event["device_id"] == "RTR-TEST"
    assert event["token_hint"] == "safe"
    assert "DEMO-DO-NOT-USE" not in result.stderr