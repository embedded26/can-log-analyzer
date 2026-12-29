"""FastAPI application factory."""

import logging
import math
import re
import time
import uuid

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from can_analyzer import __version__, metrics
from can_analyzer.api.deps import require_api_key
from can_analyzer.api.routes import busload, dbc, findings, health, messages, runs
from can_analyzer.body_limit import BodyLimitMiddleware
from can_analyzer.config import get_settings
from can_analyzer.logging_config import configure_logging, log_extra

log = logging.getLogger("can_analyzer.api")
REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="CAN Bus Log Analyzer",
        version=__version__,
        description="DBC-based CAN bus log decoding and fault analysis API.",
    )

    app.add_middleware(BodyLimitMiddleware)

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        sent_id = request.headers.get("X-Request-ID", "")
        request_id = sent_id if REQUEST_ID.fullmatch(sent_id) else uuid.uuid4().hex
        start = time.perf_counter()
        status = 500  # stays if the request handler crashes
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            seconds = time.perf_counter() - start
            metrics.observe(request, status, seconds)
            log.info(
                "request",
                extra=log_extra(
                    method=request.method,
                    path=request.url.path,
                    status=status,
                    ms=round(seconds * 1000, 2),
                    request_id=request_id,
                ),
            )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        # The error repeats the rejected input. NaN and infinity are not valid JSON, so send
        # them as text; the default handler would fail with a 500 instead.
        encoder = {float: lambda v: v if math.isfinite(v) else str(v)}
        detail = jsonable_encoder(exc.errors(), custom_encoder=encoder)
        return JSONResponse({"detail": detail}, status_code=422)

    @app.exception_handler(DataError)
    async def value_out_of_range(request: Request, exc: DataError):
        # PostgreSQL refuses, for example, an id above 32 bits or text with a NUL character.
        log.warning("value refused by the database", extra=log_extra(path=request.url.path))
        return JSONResponse({"detail": "a value is outside the supported range"}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error", extra=log_extra(path=request.url.path))
        return JSONResponse({"detail": "internal server error"}, status_code=500)

    app.include_router(health.router)
    secured = [Depends(require_api_key)]
    app.include_router(metrics.router, dependencies=secured)
    app.include_router(dbc.router, dependencies=secured)
    app.include_router(runs.router, dependencies=secured)
    app.include_router(messages.router, dependencies=secured)
    app.include_router(findings.router, dependencies=secured)
    app.include_router(busload.router, dependencies=secured)
    return app


app = create_app()
