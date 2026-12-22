-- Weather Pipeline schema, version 1 (Pass 3).
-- Applied idempotently by app.db.init_schema(). Bump the version row and
-- add a new migration step when this file changes; never edit history
-- that has already shipped in a release.

CREATE TABLE IF NOT EXISTS schema_version (
    version     INTEGER PRIMARY KEY,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO schema_version (version) VALUES (1)
ON CONFLICT (version) DO NOTHING;

-- The current snapshot of active alerts. A successful poll replaces the
-- whole snapshot in ONE transaction (see app.db.replace_snapshot), so a
-- failed poll or a failed replace leaves the previous snapshot intact.
CREATE TABLE IF NOT EXISTS alerts (
    id           TEXT PRIMARY KEY,          -- stable NWS alert id (upsert key)
    event        TEXT,
    severity     TEXT,
    certainty    TEXT,
    urgency      TEXT,
    status       TEXT,                      -- 'Actual', 'Test', ...
    headline     TEXT,
    description  TEXT,
    instruction  TEXT,
    area_desc    TEXT,
    sender_name  TEXT,
    effective    TIMESTAMPTZ,
    expires      TIMESTAMPTZ,
    ends         TIMESTAMPTZ,
    fetched_at   TIMESTAMPTZ NOT NULL
);

-- Discrete county names for one alert (areaDesc split on ';').
-- County filtering is an exact match against this table.
CREATE TABLE IF NOT EXISTS alert_counties (
    alert_id     TEXT NOT NULL REFERENCES alerts (id) ON DELETE CASCADE,
    county_name  TEXT NOT NULL,
    PRIMARY KEY (alert_id, county_name)
);

-- Structured NWS geocodes for one alert.
CREATE TABLE IF NOT EXISTS alert_geocodes (
    alert_id   TEXT NOT NULL REFERENCES alerts (id) ON DELETE CASCADE,
    code_type  TEXT NOT NULL CHECK (code_type IN ('SAME', 'UGC')),
    code       TEXT NOT NULL,               -- e.g. SAME '024031', UGC 'MDC031'
    PRIMARY KEY (alert_id, code_type, code)
);

CREATE INDEX IF NOT EXISTS idx_alert_counties_name
    ON alert_counties (lower(county_name));
CREATE INDEX IF NOT EXISTS idx_alert_geocodes_code
    ON alert_geocodes (code);

-- One row per poll attempt. 'success' rows mark the snapshot's freshness;
-- 'failed' rows are observability only and never touch the alerts tables.
CREATE TABLE IF NOT EXISTS ingestion_runs (
    id           BIGSERIAL PRIMARY KEY,
    fetched_at   TIMESTAMPTZ NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('success', 'failed')),
    alert_count  INTEGER
);
