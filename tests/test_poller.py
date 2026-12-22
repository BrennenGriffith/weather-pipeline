"""Pass 3: poller success/failure contract, with a fake repository.

The preservation guarantee lives here: on fetch failure, replace_snapshot
must NOT be called, so the last successful snapshot stays in the database.
"""
import pytest

from app.models import WeatherAlert
from app.services.nws import NWSUpstreamError
from app.services.poller import poll_once


class FakeRepo:
    def __init__(self):
        self.snapshots = []
        self.failed_runs = 0

    def replace_snapshot(self, alerts, fetched_at=None):
        self.snapshots.append(list(alerts))

    def record_failed_run(self, fetched_at=None):
        self.failed_runs += 1


def one_alert():
    return WeatherAlert(id="x1", event="Flood Watch", status="Actual")


@pytest.mark.asyncio
async def test_poll_success_replaces_snapshot():
    repo = FakeRepo()

    async def fetch_ok():
        return [one_alert()]

    assert await poll_once(repo, fetch_fn=fetch_ok) is True
    assert len(repo.snapshots) == 1
    assert repo.snapshots[0][0].id == "x1"
    assert repo.failed_runs == 0


@pytest.mark.asyncio
async def test_poll_failure_preserves_snapshot():
    repo = FakeRepo()

    async def fetch_ok():
        return [one_alert()]

    async def fetch_down():
        raise NWSUpstreamError("HTTP request failure")

    assert await poll_once(repo, fetch_fn=fetch_ok) is True
    assert await poll_once(repo, fetch_fn=fetch_down) is False
    # Still exactly one snapshot — the failed poll did not clear or
    # replace the last good one, and the failure was logged.
    assert len(repo.snapshots) == 1
    assert repo.failed_runs == 1
