import logging

import structlog


_SENSITIVE_FIELDS = frozenset({"password", "token", "api_key", "authorization", "secret"})


def redact_sensitive_fields(_logger, _method_name, event_dict):
    for key in event_dict:
        if isinstance(key, str) and key.casefold() in _SENSITIVE_FIELDS:
            event_dict[key] = "***"
    return event_dict


class _BoundLogger(structlog.stdlib.BoundLogger):
    def exception(self, event=None, *args, **kwargs):
        if kwargs.get("exc_info") is False:
            kwargs.pop("exc_info")
            return self.error(event, *args, **kwargs)
        return super().exception(event, *args, **kwargs)


def configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            redact_sensitive_fields,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=_BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=False,
    )
    logger = logging.getLogger("app")
    logger.setLevel(logging.INFO)
    if not logger.handlers and not logging.getLogger().hasHandlers():
        logger.addHandler(logging.StreamHandler())