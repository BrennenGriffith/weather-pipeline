"""Periodic NWS polling (ingestion service).

Java parallel: like a Spring @Scheduled job. An asyncio background task
calls poll_once() every POLL_INTERVAL_SECONDS; the API process starts it
from the FastAPI lifespan handler in app.main.

Failure contract: if NWS is unavailable, poll_once() returns False and
the database keeps the last successful snapshot untouched. A failed poll
is logged in ingestion_runs for observability — it is never treated as
"there are now zero alerts".
"""
import asyncio
import logging
import os
from typing import Awaitable, Callable

from app.db import AlertRepository
from app.models import WeatherAlert
from app.services.nws import fetch_md_alerts

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = int(os.getenv("POLL_INTERVAL_SECONDS", "300"))


async def poll_once(
    repo: AlertRepository,
    fetch_fn: Callable[[], Awaitable[list[WeatherAlert]]] = fetch_md_alerts,
) -> bool:
    """Run one poll. True on success (snapshot replaced), False on failure
    (snapshot preserved)."""
    try:
        alerts = await fetch_fn()
    except Exception as exc:  # NWSUpstreamError and anything unexpected
        logger.warning("NWS poll failed, keeping last snapshot: %s", exc)
        try:
            await asyncio.to_thread(repo.record_failed_run)
        except Exception:
            logger.exception("Could not record failed ingestion run")
        return False
    await asyncio.to_thread(repo.replace_snapshot, alerts)
    logger.info("NWS poll ok: %d alerts stored", len(alerts))
    return True


async def polling_loop(
    repo: AlertRepository,
    interval_seconds: int = POLL_INTERVAL_SECONDS,
    fetch_fn: Callable[[], Awaitable[list[WeatherAlert]]] = fetch_md_alerts,
) -> None:
    """Poll immediately, then every interval. Runs until cancelled."""
    while True:
        try:
            await poll_once(repo, fetch_fn=fetch_fn)
        except Exception:
            # replace_snapshot failing must not kill the loop — the next
            # cycle retries, and the old snapshot is still in place.
            logger.exception("Poll cycle failed; will retry next interval")
        await asyncio.sleep(interval_seconds)
