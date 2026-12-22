# Weather Pipeline

A free, AI-assisted software engineering challenge: this service retrieves active Maryland weather
alerts from the [National Weather Service API](https://www.weather.gov/documentation/services-web-api),
parses them, and serves them through a REST API built with FastAPI.

> Current implementation: health, readiness, and status endpoints, live NWS
> integration, PostgreSQL persistence with periodic polling, and county
> filtering.
> Docker Compose configuration and a GitHub Actions workflow are included.
> Local Kubernetes (kind) deployment is included. PostgreSQL tests on Python 3.11/3.12 and the Docker Compose
> smoke test passed in [GitHub Actions](https://github.com/BrennenGriffith/weather-pipeline/actions/runs/51128389392).

## Architecture

```mermaid
flowchart LR
    NWS["National Weather Service API<br/>api.weather.gov/alerts/active?area=MD"]
    POLLER["Poller (background task)<br/>every POLL_INTERVAL_SECONDS"]
    DB[("PostgreSQL<br/>last successful snapshot")]
    API["FastAPI app<br/>/alerts · /health · /ready · /status"]
    CLIENT["Client / curl / Swagger UI"]

    NWS -->|fetch + parse| POLLER
    POLLER -->|"replace snapshot<br/>(one transaction, success only)"| DB
    DB -->|SQL queries| API
    CLIENT --> API
```

The write path (poller → database) and the read path (client → API →
database) are separate: `/alerts` never calls NWS in snapshot mode, so an
NWS outage does not interrupt reads — the last successful snapshot keeps
being served, and `/status` shows how old it is.

## Demo (snapshot mode, live data captured 2026-12-22)

```bash
curl http://127.0.0.1:8000/status
# {"status":"ok","mode":"snapshot",
#  "last_successful_fetch":"2026-12-22T17:05:23Z",
#  "alerts_stored":5,"alerts_actual":4}

curl "http://127.0.0.1:8000/alerts"                        # count: 4 (Actual only)
curl "http://127.0.0.1:8000/alerts?include_test=true"      # count: 5 (+ NWS Test alert)
curl "http://127.0.0.1:8000/alerts?county=Southern%20Baltimore"  # count: 1
curl "http://127.0.0.1:8000/alerts?county=Baltimore"       # count: 0 (exact match only)
curl "http://127.0.0.1:8000/alerts?county_code=024510"     # count: 1 (Baltimore city, SAME)
```

Outage behavior, verified the same day: with NWS pointed at an unreachable
address, the poller logged `NWS poll failed, keeping last snapshot`, and
`/alerts`, `/ready`, and `/status` kept returning the previous snapshot
with its original `last_successful_fetch` timestamp.

### Browser screenshots (live mode, captured 2026-12-22)

These screenshots come from a local Windows run without `DATABASE_URL`.
Port 8001 was used because 8000 was already occupied. Live `/alerts`
fetches NWS on each request; the captured response contained four Actual
alerts. Counts and content change over time. The JSON screenshots show
formatted responses; the alerts image shows the start of the response.

With no stored snapshot, `/status` reports `mode: "live"` and null snapshot
fields. This differs from the earlier snapshot-mode example above.

<details>
<summary>Swagger UI — all four endpoints expanded</summary>

![Swagger UI with health, ready, status, and alerts expanded](docs/images/docs-ui.png)

</details>

Live service status:

![Status response in live mode with null snapshot fields](docs/images/status.png)

Live Maryland alerts:

![Beginning of the live alerts response, showing count 4 and a Coastal Flood Watch](docs/images/alerts.png)

## Quick start with Docker Compose

Install Docker with Compose v2, then run from the project directory:

```bash
docker compose up --build
```

Open [Swagger UI](http://localhost:8000/docs), or query `/health`, `/ready`,
and `/alerts` on port 8000. The app waits for PostgreSQL to become healthy,
applies its schema and begins polling. `/ready` returns 503 until the first
successful snapshot is stored; `/health` checks only process liveness.

The database runs on Compose's private network and is not published on the
host. The API is bound to localhost. The named volume preserves snapshots
across container restarts; `docker compose down` stops the services without
deleting that volume. The example database credentials are for local
development only, not a production deployment.

Optional: copy `.env.example` to `.env` and set a descriptive NWS user-agent
with your own contact information. Compose accepts `APP_PORT`,
`POLL_INTERVAL_SECONDS`, `POLLING_ENABLED`, `NWS_BASE_URL`, and `NWS_USER_AGENT`.
For container logs use `docker compose logs -f app`.

## Run it on local Kubernetes (kind)

Requires a running Docker engine using Linux containers, kind, kubectl,
and Bash. On Windows, Docker Desktop with its WSL2 backend and Git Bash
were verified. From Git Bash (or a Bash terminal on Linux/macOS):

```bash
cp k8s/secret.example.yaml k8s/secret.yaml
# Edit secret.yaml: replace BOTH password placeholders with the same random
# URL-safe password. Keep this file private; it is excluded from Git.
bash scripts/k8s-up.sh
kubectl --kubeconfig k8s/.kubeconfig --context kind-weather-pipeline \
  -n weather-pipeline port-forward --address 127.0.0.1 svc/weather-api 8000:8000
```

If port 8000 is occupied, use `18000:8000` and query port 18000 instead.
The script creates the dedicated `weather-pipeline` kind cluster, builds
`weather-pipeline:dev` locally, loads it into the node without pushing to a
registry, and waits for PostgreSQL before starting the API. Re-running it
rebuilds the image and recreates the API Pod. It uses an ignored local
kubeconfig and an explicit context for every deployment command.

The API has one replica and uses `Recreate` to avoid overlapping polling
workers during updates; brief downtime is expected. PostgreSQL runs in a
single StatefulSet with a 1 GiB PVC. Both Services are internal ClusterIP
Services (the database Service is headless). `/health` is the liveness
probe; `/ready` is the readiness probe. The application applies its schema
at startup. First readiness requires a successful NWS fetch; if NWS is
unavailable, rollout may time out even though the process is alive. Inspect
the API logs, fix connectivity, and rerun the script. Do not replace the
database password on an existing volume without also changing it in PostgreSQL.

Verified on Windows 11 / Docker Desktop 4.103.0 / kind 0.33.0,
Kubernetes 1.37.0, and kubectl 1.36.1 on 2026-12-22:

```text
weather-api Pod: 1/1 Running
weather-db-0:    1/1 Running
data-weather-db-0: Bound, 1Gi, RWO, storage class standard
/health -> 200
/ready  -> 503 before the first successful poll, then 200
/status -> snapshot, 5 stored, 4 Actual
/alerts -> 4 alerts
API logs: NWS poll ok: 5 alerts stored
```

For the first readiness observation, polling was temporarily disabled and
then the app's real NWS `poll_once()` was invoked inside the API Pod. For
the recovery exercise, polling stayed disabled so a new immediate fetch
could not replace the evidence: deleting only the API Pod produced a new
ready Pod in about 2.4 seconds, with the same timestamp and full alert
response. The database Pod and PVC were unchanged. Scheduled polling was
then restored and a normal script rerun logged another successful fetch.
Port-forward connections target a particular Pod: reconnect after replacement.

Inspect the deployment from the repository root:

```bash
kubectl --kubeconfig k8s/.kubeconfig --context kind-weather-pipeline \
  -n weather-pipeline get pods,svc,pvc
kubectl --kubeconfig k8s/.kubeconfig --context kind-weather-pipeline \
  -n weather-pipeline logs deployment/weather-api
```

This single-node learning setup has local storage, no high availability,
and no Ingress. Data survives API Pod deletion; **deleting the kind cluster
destroys its database volume**. For deliberate cleanup of this disposable
cluster only (the script does not touch Docker Compose):

```bash
bash scripts/k8s-down.sh --confirm
```

The teardown guard and shell syntax were checked; cluster deletion was not
executed during the verification above so the running demo remains available.

## Run it locally

Requires Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m uvicorn app.main:app --reload
```

On Windows (PowerShell), from the project directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Then verify:

```bash
curl http://127.0.0.1:8000/health
# {"status":"ok","service":"weather-pipeline"}

curl http://127.0.0.1:8000/alerts
# {"count": <n>, "area": "MD", "alerts": [ ...live Maryland alerts... ]}
```

Interactive API docs (Swagger UI, generated by FastAPI from the code):
http://127.0.0.1:8000/docs

## Run it with PostgreSQL (persistence + polling)

With `DATABASE_URL` set, the app stores alerts in PostgreSQL and a
background poller refreshes them from NWS every
`POLL_INTERVAL_SECONDS` (default 300). `GET /alerts` then serves the
stored snapshot — if NWS goes down, the last successful snapshot keeps
being served; a failed poll never clears it. If the database is unavailable
at startup, the app fails rather than silently switching to live fetching.
Once running, a database error or absence of any successful snapshot is
reported as HTTP 503 by `/alerts` and `/ready`. The last successful poll
timestamp is available from `/ready`; cached alerts may be stale during an
upstream outage. Always consult the official NWS for safety decisions.

```bash
# any local Postgres works; this creates the example user/database
psql -c "CREATE USER weather WITH PASSWORD 'weather';"
psql -c "CREATE DATABASE weather_pipeline OWNER weather;"

cp .env.example .env   # or export the variables yourself
export DATABASE_URL=postgresql://weather:weather@localhost:5432/weather_pipeline
python -m uvicorn app.main:app
```

The schema (`db/schema.sql`) is applied automatically at startup.

### `GET /alerts` query parameters

| Parameter | Default | Meaning |
|---|---|---|
| `county` | — | Exact county/zone name from the alert's area list, case-insensitive (e.g. `?county=Southern Baltimore`). Not a substring search. |
| `county_code` | — | NWS geocode: SAME FIPS (e.g. `024510`) or UGC (e.g. `MDZ011`) |
| `include_test` | `false` | Only `status="Actual"` alerts by default; `true` also returns NWS Test/Exercise alerts |

Without `DATABASE_URL`, `/alerts` keeps the simple behavior: live-fetch
from NWS on each request, with the same filters applied in memory.

## Run the tests

```bash
python -m pytest -q
```

Tests do **not** call the real NWS API - parsing is tested with a sample
payload, and the `/alerts` endpoint is tested with a dependency override
(fake fetcher). HTTP integration tests use a mock HTTP transport to verify
request construction, timeouts, error statuses, and malformed payloads.

To run the real database integration tests, use a **disposable** PostgreSQL
database (the tests clear its alert tables) and set `TEST_DATABASE_URL` to
its connection string. The GitHub Actions workflow provisions PostgreSQL
16 for the test matrix and also defines a separate Docker Compose smoke test
that seeds a deterministic alert and verifies the API reads it from the DB.

## How a request flows

### `GET /health`
1. Uvicorn (the HTTP server) receives the request.
2. FastAPI matches the path to the `health()` function via `@app.get("/health")`.
3. The function returns a `HealthResponse` object.
4. FastAPI/Pydantic serialize it to JSON and return HTTP 200.

No external calls are made — that's deliberate. Health must answer even if
every downstream system is down.

### `GET /alerts`
With a database configured, this endpoint reads the stored snapshot via
the repository (no NWS call at all). The flow below is the no-database
fallback, which the poller also uses when refreshing the snapshot:

1. FastAPI runs the `provide_alerts` dependency first (dependency
   injection, like Spring injecting a service).
2. `fetch_md_alerts()` (in `app/services/nws.py`) makes an async HTTPS GET to
   `https://api.weather.gov/alerts/active?area=MD` with a descriptive
   `User-Agent` header (NWS requires this) using `httpx`.
3. NWS returns a GeoJSON `FeatureCollection`. `parse_alerts()` walks
   `features[].properties` and maps each one onto a `WeatherAlert` model —
   skipping entries without an ID. Invalid upstream response structures or
   field values are treated as upstream failures.
4. The route wraps the list in `AlertsResponse(count, area, alerts)`.
5. FastAPI serializes it to JSON (using the NWS-style field names, e.g.
   `areaDesc`) and returns HTTP 200. If NWS itself fails or sends an invalid
   response, the exception handler returns a generic HTTP 502 Bad Gateway
   without exposing internal exception details.

## Layout

```
app/
  main.py          # FastAPI app + routes + startup (lifespan)
  models.py        # Pydantic DTOs: WeatherAlert, AlertsResponse, HealthResponse
  db.py            # PostgreSQL repository (psycopg 3, explicit SQL)
  services/
    nws.py         # NWS client: fetch_md_alerts(), parse_alerts(), filter_alerts()
    poller.py      # Background polling; failures keep the last snapshot
db/
  schema.sql       # Versioned schema (v1), applied at startup
tests/
  test_health.py
  test_nws_parsing.py
  test_alerts_endpoint.py
  test_nws_http.py
  test_filtering.py        # geocode parsing + county/test filtering
  test_poller.py           # poll success/failure contract (fake repo)
  test_alerts_db_path.py   # /alerts served from the repository
  test_status.py           # /status in live and snapshot modes
  test_db_integration.py   # real-Postgres tests (needs TEST_DATABASE_URL)
.github/workflows/ci.yml # Python 3.11/3.12 + PostgreSQL + Compose smoke test
k8s/                 # kind manifests: namespace, config, secret template,
                     # Postgres StatefulSet, API Deployment + Services
scripts/             # k8s-up.sh / k8s-down.sh (local kind lifecycle)
docs/images/         # README screenshots
Dockerfile           # Non-root Python service image
compose.yaml         # Local app and PostgreSQL services
requirements.txt      # runtime dependencies (pinned)
requirements-dev.txt  # + pytest
pyproject.toml        # project metadata + pytest config
```

## Cost

$0. The NWS API is free with no API key. Everything in the core project
runs locally.

## License

MIT. See [LICENSE](LICENSE).
