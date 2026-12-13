import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from sensorhub import __version__, db
from sensorhub.api.routes import deliveries, devices, events, rules, targets
from sensorhub.config import get_settings
from sensorhub.logs import request_id_var, setup_logging
from sensorhub.metrics import BUILD_INFO, HTTP_LATENCY, HTTP_REQUESTS

log = logging.getLogger("sensorhub.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging("api", settings.log_level)
    if app.state.init_db:
        db.init_engine(settings.database_url, pool_size=10, max_overflow=5)
    BUILD_INFO.labels(__version__, "api").set(1)
    log.info("api started", extra={"version": __version__, "environment": settings.environment})
    yield
    log.info("api stopping")


def create_app(init_db: bool = True) -> FastAPI:
    app = FastAPI(
        title="SensorHub",
        version=__version__,
        description="IoT event broker: ingest sensor events, evaluate rules, deliver webhooks.",
        lifespan=lifespan,
    )
    app.state.init_db = init_db

    @app.middleware("http")
    async def observe(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["x-request-id"] = request_id
            return response
        finally:
            elapsed = time.perf_counter() - start
            route = request.scope.get("route")
            route_path = getattr(route, "path", "unmatched")
            HTTP_REQUESTS.labels(request.method, route_path, str(status_code)).inc()
            HTTP_LATENCY.labels(request.method, route_path).observe(elapsed)
            if route_path not in ("/healthz", "/readyz", "/metrics"):
                log.info(
                    "request",
                    extra={
                        "method": request.method,
                        "route": route_path,
                        "status": status_code,
                        "duration_ms": round(elapsed * 1000, 2),
                    },
                )
            request_id_var.reset(token)

    @app.get("/healthz", tags=["ops"], include_in_schema=False)
    def healthz() -> dict[str, str]:
        """Liveness: the process is up. Deliberately does not touch the database.

        Also reports the running version, so a rollout can be verified per pod.
        """
        return {"status": "ok", "version": __version__}

    @app.get("/readyz", tags=["ops"], include_in_schema=False)
    def readyz() -> Response:
        """Readiness: only receive traffic when the database is reachable."""
        try:
            with db.get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            log.warning("readiness check failed", exc_info=True)
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    @app.get("/metrics", tags=["ops"], include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    for module in (devices, events, targets, rules, deliveries):
        app.include_router(module.router)
    return app


app = create_app()
