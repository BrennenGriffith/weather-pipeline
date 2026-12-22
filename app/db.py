"""PostgreSQL persistence — psycopg 3, explicit SQL, no ORM.

Java parallel: this is a hand-written JDBC repository (DAO) instead of
JPA/Hibernate. Every query is visible SQL with %s placeholders — psycopg
sends values separately from the SQL text, so user input (e.g. a county
name) can never become SQL. That separation is the SQL-injection defense.

Snapshot rule (the important one): the alerts tables hold the LAST
SUCCESSFUL poll. replace_snapshot() swaps the whole snapshot inside one
transaction, so:
  - a failed NWS poll never calls it  -> old snapshot stays, and
  - a failure mid-replace rolls back  -> old snapshot stays.
Failure is never interpreted as "zero active alerts".
"""
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import psycopg
from psycopg.rows import dict_row

from app.models import WeatherAlert

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"

# DATABASE_URL example: postgresql://weather:weather@localhost:5432/weather_pipeline


def default_conn_factory():
    """Open a new psycopg connection from DATABASE_URL."""
    return psycopg.connect(os.getenv("DATABASE_URL", ""), row_factory=dict_row, connect_timeout=5)


class AlertRepository:
    """All SQL for the alerts snapshot. One instance per process."""

    def __init__(self, conn_factory: Callable = default_conn_factory):
        # A factory (not a single connection) so each operation gets a
        # fresh connection — psycopg connections are not safe to share
        # across the poller task and request handlers.
        self._conn_factory = conn_factory

    # -- schema ---------------------------------------------------------

    def init_schema(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self._conn_factory() as conn:
            conn.execute(sql)

    # -- writes ----------------------------------------------------------

    def replace_snapshot(
        self, alerts: list[WeatherAlert], fetched_at: Optional[datetime] = None
    ) -> None:
        """Atomically replace the current snapshot with `alerts`.

        Upserts by stable NWS id within the replace, so a payload that
        lists the same alert twice cannot violate the primary key.
        """
        fetched_at = fetched_at or datetime.now(timezone.utc)
        with self._conn_factory() as conn:
            with conn.transaction():
                conn.execute("DELETE FROM alert_geocodes")
                conn.execute("DELETE FROM alert_counties")
                conn.execute("DELETE FROM alerts")
                for a in alerts:
                    conn.execute(
                        """
                        INSERT INTO alerts (id, event, severity, certainty,
                            urgency, status, headline, description,
                            instruction, area_desc, sender_name, effective,
                            expires, ends, fetched_at)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (id) DO UPDATE SET
                            event = EXCLUDED.event,
                            severity = EXCLUDED.severity,
                            status = EXCLUDED.status,
                            headline = EXCLUDED.headline,
                            expires = EXCLUDED.expires,
                            fetched_at = EXCLUDED.fetched_at
                        """,
                        (
                            a.id, a.event, a.severity, a.certainty, a.urgency,
                            a.status, a.headline, a.description, a.instruction,
                            a.area_desc, a.sender_name, a.effective, a.expires,
                            a.ends, fetched_at,
                        ),
                    )
                    for county in dict.fromkeys(a.counties):
                        conn.execute(
                            "INSERT INTO alert_counties (alert_id, county_name)"
                            " VALUES (%s, %s) ON CONFLICT DO NOTHING",
                            (a.id, county),
                        )
                    for code_type, codes in (
                        ("SAME", a.same_codes),
                        ("UGC", a.ugc_codes),
                    ):
                        for code in dict.fromkeys(codes):
                            conn.execute(
                                "INSERT INTO alert_geocodes"
                                " (alert_id, code_type, code)"
                                " VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                                (a.id, code_type, code),
                            )
                conn.execute(
                    "INSERT INTO ingestion_runs (fetched_at, status, alert_count)"
                    " VALUES (%s, 'success', %s)",
                    (fetched_at, len(alerts)),
                )

    def record_failed_run(
        self, fetched_at: Optional[datetime] = None
    ) -> None:
        """Log a failed poll for observability. Never touches alerts."""
        fetched_at = fetched_at or datetime.now(timezone.utc)
        with self._conn_factory() as conn:
            conn.execute(
                "INSERT INTO ingestion_runs (fetched_at, status, alert_count)"
                " VALUES (%s, 'failed', NULL)",
                (fetched_at,),
            )

    # -- reads -----------------------------------------------------------

    def list_alerts(
        self,
        county: Optional[str] = None,
        county_code: Optional[str] = None,
        include_test: bool = False,
    ) -> list[WeatherAlert]:
        """Read the current snapshot, applying the /alerts filter rules.

        Same rules as app.services.nws.filter_alerts, expressed in SQL.
        All user input goes through %s placeholders.
        """
        clauses: list[str] = []
        params: list = []
        if not include_test:
            clauses.append("a.status = 'Actual'")
        if county:
            clauses.append(
                "EXISTS (SELECT 1 FROM alert_counties c"
                " WHERE c.alert_id = a.id AND lower(c.county_name) = lower(%s))"
            )
            params.append(county)
        if county_code:
            clauses.append(
                "EXISTS (SELECT 1 FROM alert_geocodes g"
                " WHERE g.alert_id = a.id AND upper(g.code) = upper(%s))"
            )
            params.append(county_code)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT a.id, a.event, a.severity, a.certainty, a.urgency,
                   a.status, a.headline, a.description, a.instruction,
                   a.area_desc, a.sender_name, a.effective, a.expires, a.ends,
                   COALESCE((SELECT array_agg(county_name ORDER BY county_name)
                             FROM alert_counties c WHERE c.alert_id = a.id),
                            '{{}}') AS counties,
                   COALESCE((SELECT array_agg(code ORDER BY code)
                             FROM alert_geocodes g
                             WHERE g.alert_id = a.id AND g.code_type = 'SAME'),
                            '{{}}') AS same_codes,
                   COALESCE((SELECT array_agg(code ORDER BY code)
                             FROM alert_geocodes g
                             WHERE g.alert_id = a.id AND g.code_type = 'UGC'),
                            '{{}}') AS ugc_codes
            FROM alerts a
            {where}
            ORDER BY a.effective DESC NULLS LAST, a.id
        """
        with self._conn_factory() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            WeatherAlert(
                id=r["id"], event=r["event"], severity=r["severity"],
                certainty=r["certainty"], urgency=r["urgency"],
                status=r["status"], headline=r["headline"],
                description=r["description"], instruction=r["instruction"],
                areaDesc=r["area_desc"], senderName=r["sender_name"],
                effective=r["effective"], expires=r["expires"], ends=r["ends"],
                counties=list(r["counties"] or []),
                same_codes=list(r["same_codes"] or []),
                ugc_codes=list(r["ugc_codes"] or []),
            )
            for r in rows
        ]

    def snapshot_counts(self) -> tuple[int, int]:
        """(total stored alerts, alerts with status='Actual') in the snapshot."""
        with self._conn_factory() as conn:
            row = conn.execute(
                "SELECT count(*) AS total,"
                " count(*) FILTER (WHERE status = 'Actual') AS actual"
                " FROM alerts"
            ).fetchone()
        return int(row["total"]), int(row["actual"])

    def last_successful_fetch(self) -> Optional[datetime]:
        with self._conn_factory() as conn:
            row = conn.execute(
                "SELECT max(fetched_at) AS last FROM ingestion_runs"
                " WHERE status = 'success'"
            ).fetchone()
        return row["last"] if row else None
