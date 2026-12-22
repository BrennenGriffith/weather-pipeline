"""Pass 3: real-PostgreSQL integration test.

Skipped unless TEST_DATABASE_URL points at a disposable database, e.g.:
  TEST_DATABASE_URL=postgresql://weather:weather@localhost:5432/weather_test \
      python -m pytest tests/test_db_integration.py -q

This is the test that proves the SQL in app/db.py actually runs — the
unit tests above use fakes and cannot prove that.
"""
import os
from datetime import datetime, timezone

import psycopg
import pytest
from psycopg.rows import dict_row

from app.db import AlertRepository
from app.models import WeatherAlert

TEST_DB = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DB, reason="TEST_DATABASE_URL not set (disposable Postgres required)"
)


def repo():
    def factory():
        return psycopg.connect(TEST_DB, row_factory=dict_row)

    r = AlertRepository(conn_factory=factory)
    r.init_schema()
    # Start from a clean snapshot in the disposable test database.
    with factory() as conn:
        conn.execute("DELETE FROM alert_geocodes")
        conn.execute("DELETE FROM alert_counties")
        conn.execute("DELETE FROM alerts")
        conn.execute("DELETE FROM ingestion_runs")
    return r


def alert(id, status="Actual", counties=("Montgomery",), ugc=("MDC031",)):
    return WeatherAlert(
        id=id, event="Flood Watch", status=status,
        effective=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
        counties=list(counties), ugc_codes=list(ugc), same_codes=["024031"],
    )


def test_snapshot_roundtrip_and_filters():
    r = repo()
    r.replace_snapshot([alert("1"), alert("2", status="Test")])
    assert r.snapshot_counts() == (2, 1)
    # Default: Test excluded. include_test=True: both.
    assert [a.id for a in r.list_alerts()] == ["1"]
    assert {a.id for a in r.list_alerts(include_test=True)} == {"1", "2"}
    # County filters, both forms.
    assert [a.id for a in r.list_alerts(county="montgomery")] == ["1"]
    assert r.list_alerts(county="Garrett") == []
    assert [a.id for a in r.list_alerts(county_code="mdc031")] == ["1"]
    assert r.last_successful_fetch() is not None


def test_replace_is_atomic_snapshot_not_append():
    r = repo()
    r.replace_snapshot([alert("1"), alert("2")], )
    r.replace_snapshot([alert("3")])
    # The second successful poll replaces the first snapshot entirely —
    # alerts that are no longer active must not linger.
    assert [a.id for a in r.list_alerts()] == ["3"]
