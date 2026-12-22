"""Pass 3: /alerts serves from the repository when one is configured,
and passes the query filters through to it."""
from fastapi.testclient import TestClient
from datetime import datetime, timezone

import psycopg

from app.main import app
from app.models import WeatherAlert

client = TestClient(app)


class StubRepo:
    def __init__(self):
        self.calls = []

    def last_successful_fetch(self):
        return datetime(2026, 12, 22, tzinfo=timezone.utc)

    def list_alerts(self, county=None, county_code=None, include_test=False):
        self.calls.append((county, county_code, include_test))
        return [
            WeatherAlert(
                id="db-1", event="Flood Watch", status="Actual",
                counties=["Montgomery"], ugc_codes=["MDC031"],
            )
        ]


def test_alerts_served_from_repository():
    repo = StubRepo()
    app.state.alert_repository = repo
    try:
        response = client.get(
            "/alerts", params={"county": "Montgomery", "county_code": "MDC031"}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 1
        assert body["alerts"][0]["id"] == "db-1"
        assert repo.calls == [("Montgomery", "MDC031", False)]
    finally:
        app.state.alert_repository = None


def test_readiness_without_database():
    assert client.get("/ready").json() == {"status": "ready", "mode": "live"}


def test_initial_snapshot_missing():
    repo = StubRepo()
    repo.last_successful_fetch = lambda: None
    app.state.alert_repository = repo
    try:
        assert client.get("/ready").status_code == 503
        assert client.get("/alerts").status_code == 503
        assert client.get("/health").status_code == 200
    finally:
        app.state.alert_repository = None


def test_snapshot_ready():
    app.state.alert_repository = StubRepo()
    try:
        response = client.get("/ready")
        assert response.status_code == 200
        assert response.json()["mode"] == "snapshot"
        assert response.json()["last_successful_fetch"]
    finally:
        app.state.alert_repository = None


def test_database_unavailable():
    class DownRepo(StubRepo):
        def last_successful_fetch(self):
            raise psycopg.OperationalError("private connection details")

    app.state.alert_repository = DownRepo()
    try:
        assert client.get("/ready").status_code == 503
        assert client.get("/alerts").json() == {"detail": "Database unavailable"}
        assert client.get("/health").status_code == 200
    finally:
        app.state.alert_repository = None
