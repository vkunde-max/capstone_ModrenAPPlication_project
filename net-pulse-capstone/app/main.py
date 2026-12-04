import os
import re
import time
import traceback
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.db.database import Base, engine
from app.db import models
from app.logging_config import configure_logging
from app.routes.alerts import router as alerts_router
from app.routes.devices import router as devices_router
from app.routes.health import router as health_router
from app.services.device_service import (
	DeviceAlreadyExistsError,
	DeviceNotFoundError,
)

@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
	configure_logging()
	Base.metadata.create_all(bind=engine)
	yield


app = FastAPI(title="Netpulse API", lifespan=lifespan)
logger = structlog.get_logger(__name__)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
	structlog.contextvars.clear_contextvars()
	started = time.perf_counter()
	status_code = 500
	try:
		header = request.headers.get("X-Request-ID", "")
		request_id = (
			header if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", header)
			else uuid.uuid4().hex
		)
		structlog.contextvars.bind_contextvars(request_id=request_id)
		response = await call_next(request)
		status_code = response.status_code
		response.headers["X-Request-ID"] = request_id
		return response
	except Exception as error:
		frames = [
			{
				"file": os.path.basename(frame.f_code.co_filename),
				"line": line,
				"function": frame.f_code.co_name,
			}
			for frame, line in traceback.walk_tb(error.__traceback__)
		]
		logger.exception(
			"request_failed", error_type=type(error).__name__, stack_trace=frames,
			exc_info=False,
		)
		raise
	finally:
		try:
			route = request.scope.get("route")
			logger.info(
				"request_completed",
				method=request.method,
				path=getattr(route, "path", request.url.path),
				status_code=status_code,
				duration_ms=round((time.perf_counter() - started) * 1000, 3),
			)
		finally:
			structlog.contextvars.clear_contextvars()


@app.exception_handler(DeviceAlreadyExistsError)
async def handle_device_already_exists(
	request: Request, error: DeviceAlreadyExistsError
) -> JSONResponse:
	logger.warning(
		"device_request_failed", error_type=type(error).__name__, device_id=error.device_id
	)
	return JSONResponse(
		status_code=409,
		content={"detail": str(error)},
	)


@app.exception_handler(DeviceNotFoundError)
async def handle_device_not_found(
	request: Request, error: DeviceNotFoundError
) -> JSONResponse:
	logger.warning(
		"device_request_failed", error_type=type(error).__name__, device_id=error.device_id
	)
	return JSONResponse(
		status_code=404,
		content={"detail": str(error)},
	)


app.include_router(devices_router)
app.include_router(alerts_router)
app.include_router(health_router)