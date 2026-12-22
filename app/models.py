"""Data models for weather alerts.

Java parallel: these Pydantic models are like Java DTOs / records with
built-in validation and JSON serialization. When FastAPI returns one,
it automatically becomes JSON — similar in spirit to Jackson in Spring,
but declared on the model itself.
"""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class WeatherAlert(BaseModel):
    """One normalized NWS alert — only the fields we actually use."""

    id: str
    event: Optional[str] = None          # e.g. "Winter Storm Warning"
    severity: Optional[str] = None       # e.g. "Severe", "Moderate", "Unknown"
    certainty: Optional[str] = None
    urgency: Optional[str] = None
    status: Optional[str] = None         # e.g. "Actual", "Test"
    headline: Optional[str] = None
    description: Optional[str] = None
    instruction: Optional[str] = None
    area_desc: Optional[str] = Field(default=None, alias="areaDesc")
    sender_name: Optional[str] = Field(default=None, alias="senderName")
    effective: Optional[datetime] = None
    expires: Optional[datetime] = None
    ends: Optional[datetime] = None
    # Structured location data (Pass 3). `counties` is areaDesc split into
    # discrete names — exact-match filtering uses this list, never a
    # substring search over the raw areaDesc text. The codes come from the
    # NWS `geocode` object: SAME = 6-digit FIPS (e.g. 024031 = Montgomery
    # County, MD), UGC = zone/county code (e.g. MDC031).
    counties: list[str] = Field(default_factory=list)
    same_codes: list[str] = Field(default_factory=list)
    ugc_codes: list[str] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class AlertsResponse(BaseModel):
    """Wrapper returned by GET /alerts."""

    count: int
    area: str = "MD"
    alerts: list[WeatherAlert]


class HealthResponse(BaseModel):
    status: str
    service: str
