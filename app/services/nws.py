"""National Weather Service client.

Java parallel: this is a service class, like a Spring @Service that wraps a
RestTemplate/WebClient call. It owns *how* we talk to NWS, so route handlers
in main.py only care about *what* they return.
"""
import os
from typing import Any

import httpx

from app.models import WeatherAlert

NWS_BASE_URL = os.getenv("NWS_BASE_URL", "https://api.weather.gov")
# NWS requires a descriptive User-Agent and rejects generic library defaults.
NWS_USER_AGENT = os.getenv(
    "NWS_USER_AGENT", "weather-pipeline/0.1 (contact: you@example.com)"
)


class NWSUpstreamError(Exception):
    """The NWS request failed or returned an invalid response."""


def parse_alerts(payload: dict[str, Any]) -> list[WeatherAlert]:
    """Parse the NWS GeoJSON FeatureCollection into WeatherAlert objects.

    NWS shape:
      { "type": "FeatureCollection",
        "features": [ { "properties": { ...alert fields... } }, ... ] }

    This function is pure (no I/O) so it is easy to unit-test with a fixture,
    exactly like testing a JSON deserializer in Java.
    """
    alerts: list[WeatherAlert] = []
    for feature in payload.get("features", []):
        props = feature.get("properties") or {}
        if not props.get("id"):
            continue
        geocode = props.get("geocode") or {}
        area_desc = props.get("areaDesc") or ""
        alerts.append(
            WeatherAlert(
                id=props["id"],
                event=props.get("event"),
                severity=props.get("severity"),
                certainty=props.get("certainty"),
                urgency=props.get("urgency"),
                status=props.get("status"),
                headline=props.get("headline"),
                description=props.get("description"),
                instruction=props.get("instruction"),
                areaDesc=props.get("areaDesc"),
                senderName=props.get("senderName"),
                effective=props.get("effective"),
                expires=props.get("expires"),
                ends=props.get("ends"),
                counties=[
                    part.strip() for part in area_desc.split(";") if part.strip()
                ],
                same_codes=list(geocode.get("SAME") or []),
                ugc_codes=list(geocode.get("UGC") or []),
            )
        )
    return alerts


def filter_alerts(
    alerts: list[WeatherAlert],
    county: str | None = None,
    county_code: str | None = None,
    include_test: bool = False,
) -> list[WeatherAlert]:
    """Apply the /alerts query filters in memory.

    Used on the live-fetch fallback path; the database path applies the
    same rules in SQL (app.db.AlertRepository.list_alerts). Rules:
    - Default: only status == 'Actual' (excludes NWS Test/Exercise alerts).
      include_test=True returns every status.
    - county: exact, case-insensitive match against the alert's discrete
      county names — never a substring search over areaDesc.
    - county_code: exact match against the structured SAME/UGC geocodes,
      case-insensitive (e.g. 'MDC031' or '024031').
    """
    result = alerts
    if not include_test:
        result = [a for a in result if a.status == "Actual"]
    if county:
        wanted = county.strip().lower()
        result = [
            a for a in result if wanted in [c.lower() for c in a.counties]
        ]
    if county_code:
        wanted_code = county_code.strip().upper()
        result = [
            a
            for a in result
            if wanted_code in [c.upper() for c in a.same_codes + a.ugc_codes]
        ]
    return result


async def fetch_md_alerts() -> list[WeatherAlert]:
    """Fetch live active alerts for Maryland from NWS.

    The route handler translates NWSUpstreamError into HTTP 502.
    """
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            return await request_md_alerts(client)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise NWSUpstreamError("HTTP client failure") from exc


async def request_md_alerts(client: httpx.AsyncClient) -> list[WeatherAlert]:
    """Request and validate alerts using a real or test HTTP client."""
    url = f"{NWS_BASE_URL.rstrip('/')}/alerts/active"
    headers = {
        "User-Agent": NWS_USER_AGENT,
        "Accept": "application/geo+json",
    }
    try:
        response = await client.get(url, params={"area": "MD"}, headers=headers)
        response.raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise NWSUpstreamError("HTTP request failure") from exc

    try:
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("features"), list):
            raise ValueError("Expected a features array")
        for feature in payload["features"]:
            if not isinstance(feature, dict) or not isinstance(feature.get("properties"), dict):
                raise ValueError("Expected feature properties")
        return parse_alerts(payload)
    except ValueError as exc:
        raise NWSUpstreamError("Invalid alert response") from exc
