"""Weather Pipeline API — application entry point.

Java parallel: this file is the equivalent of a Spring Boot main class +
@RestController classes combined. A decorator (@app.get) turns a plain
Python function into an HTTP endpoint, and FastAPI serializes the return
value to JSON automatically.

Pass 3 data flow: when DATABASE_URL is configured, startup (lifespan)
creates the alert repository, applies the schema, and starts the polling
task; GET /alerts then serves the stored snapshot. Without DATABASE_URL
the app keeps the Pass 1/2 behavior — live-fetch from NWS per request —
so local runs and unit tests need no database.
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.models import AlertsResponse, HealthResponse
from app.services.nws import NWSUpstreamError, fetch_md_alerts, filter_alerts

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown, like Spring's @PostConstruct / @PreDestroy."""
    app.state.alert_repository = None
    app.state.poll_task = None
    if os.getenv("DATABASE_URL"):
        try:
            from app.db import AlertRepository
            from app.services.poller import polling_loop

            repo = AlertRepository()
            await asyncio.to_thread(repo.init_schema)
            app.state.alert_repository = repo
            if os.getenv("POLLING_ENABLED", "true").lower() != "false":
                app.state.poll_task = asyncio.create_task(polling_loop(repo))
            logger.info("Database persistence enabled; serving stored snapshots")
        except Exception:
            # A configured database is a required dependency. Do not
            # silently change the service into live-fetch mode.
            logger.exception("Database setup failed")
            raise
    else:
        logger.info("DATABASE_URL not set; /alerts will live-fetch from NWS")
    try:
        yield
    finally:
        if app.state.poll_task is not None:
            app.state.poll_task.cancel()
            with suppress(asyncio.CancelledError):
                await app.state.poll_task


app = FastAPI(
    title="Weather Pipeline",
    description="Active Maryland weather alerts from the National Weather Service.",
    version="0.2.0",
    lifespan=lifespan,
)
# Default for code paths that run without the lifespan (e.g. TestClient
# used without a context manager in unit tests).
app.state.alert_repository = None
app.state.poll_task = None


@app.get("/health", response_model=HealthResponse, tags=["health"])
async def health() -> HealthResponse:
    """Liveness check. No external calls — if this answers, the process is up.

    Every production system (and later, Kubernetes) needs an endpoint like
    this that load balancers / probes can poll without depending on a
    downstream API or database.
    """
    return HealthResponse(status="ok", service="weather-pipeline")


@app.get("/ready", tags=["health"])
async def ready(request: Request):
    """Readiness check: persisted mode requires a successful snapshot."""
    repo = getattr(request.app.state, "alert_repository", None)
    if repo is None:
        return {"status": "ready", "mode": "live"}
    try:
        last_fetch = await asyncio.to_thread(repo.last_successful_fetch)
    except psycopg.Error as exc:
        raise HTTPException(503, "Database unavailable") from exc
    if last_fetch is None:
        raise HTTPException(503, "Waiting for first successful poll")
    return {"status": "ready", "mode": "snapshot", "last_successful_fetch": last_fetch}


@app.get("/status", tags=["health"])
async def status(request: Request):
    """Operational status for humans (dashboards, demos, runbooks).

    Unlike /health (liveness, checks nothing) and /ready (readiness,
    answers 200/503 only), /status shows *what the service knows*: which
    mode it is in, when the last successful poll happened, and how many
    alerts the snapshot holds. In live mode the snapshot fields are null —
    there is no snapshot, and the endpoint says so instead of inventing
    numbers.
    """
    repo = getattr(request.app.state, "alert_repository", None)
    if repo is None:
        return {
            "status": "ok",
            "mode": "live",
            "last_successful_fetch": None,
            "alerts_stored": None,
            "alerts_actual": None,
        }
    try:
        last_fetch = await asyncio.to_thread(repo.last_successful_fetch)
        total, actual = await asyncio.to_thread(repo.snapshot_counts)
    except psycopg.Error as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {
        "status": "ok",
        "mode": "snapshot",
        "last_successful_fetch": last_fetch,
        "alerts_stored": total,
        "alerts_actual": actual,
    }


async def provide_alerts(
    request: Request,
    county: str | None = None,
    county_code: str | None = None,
    include_test: bool = False,
) -> AlertsResponse:
    """Dependency that supplies GET /alerts, from the DB snapshot when
    persistence is enabled, otherwise from a live NWS fetch.

    Query parameters (declared here, so FastAPI parses them for the route):
    - county: exact county name, case-insensitive (e.g. ?county=Montgomery)
    - county_code: NWS SAME or UGC code (e.g. ?county_code=MDC031)
    - include_test: default false — only status='Actual' alerts are
      returned; true also returns NWS Test/Exercise alerts.

    Serving from the snapshot is what preserves service during an NWS
    outage: the endpoint never needs NWS to be up.
    """
    repo = getattr(request.app.state, "alert_repository", None)
    if repo is not None:
        try:
            if await asyncio.to_thread(repo.last_successful_fetch) is None:
                raise HTTPException(503, "Waiting for first successful poll")
            alerts = await asyncio.to_thread(
                repo.list_alerts,
                county=county, county_code=county_code, include_test=include_test,
            )
        except psycopg.Error as exc:
            raise HTTPException(503, "Database unavailable") from exc
        return AlertsResponse(count=len(alerts), area="MD", alerts=alerts)
    live = await fetch_md_alerts()
    alerts = filter_alerts(
        live, county=county, county_code=county_code, include_test=include_test
    )
    return AlertsResponse(count=len(alerts), area="MD", alerts=alerts)


@app.get("/alerts", response_model=AlertsResponse, tags=["alerts"])
async def get_alerts(response: AlertsResponse = Depends(provide_alerts)):
    """Return active alerts for Maryland (see provide_alerts for filters).

    Depends() is FastAPI dependency injection — the same idea as Spring
    injecting a service into a controller. Tests override this dependency
    with fake data instead of calling the real NWS API or a database.
    """
    return response


@app.exception_handler(NWSUpstreamError)
async def nws_error_handler(request: Request, exc: NWSUpstreamError):
    """Translate an upstream NWS failure into 502 Bad Gateway for our caller."""
    logger.warning("NWS upstream request failed: %s", exc)
    return JSONResponse(
        status_code=502,
        content={"detail": "National Weather Service request failed"},
    )
