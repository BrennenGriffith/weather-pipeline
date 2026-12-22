"""Pass 7: /status endpoint — live mode and snapshot mode."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_status_live_mode():
    response = client.get("/status")
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "live"
    assert body["last_successful_fetch"] is None
    assert body["alerts_stored"] is None


class StubRepo:
    def last_successful_fetch(self):
        return datetime(2026, 12, 22, 16, 56, tzinfo=timezone.utc)

    def snapshot_counts(self):
        return (5, 4)


def test_status_snapshot_mode():
    app.state.alert_repository = StubRepo()
    try:
        response = client.get("/status")
        assert response.status_code == 200
        body = response.json()
        assert body["mode"] == "snapshot"
        assert body["alerts_stored"] == 5
        assert body["alerts_actual"] == 4
        assert body["last_successful_fetch"].startswith("2026-12-22T16:56")
    finally:
        app.state.alert_repository = None
