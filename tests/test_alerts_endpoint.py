from fastapi.testclient import TestClient

from app.main import app, provide_alerts
from app.models import AlertsResponse, WeatherAlert

client = TestClient(app)


async def fake_provide_alerts():
    return AlertsResponse(
        count=1,
        area="MD",
        alerts=[
            WeatherAlert(
                id="fake-1",
                event="Flood Watch",
                severity="Moderate",
                status="Actual",
                areaDesc="Frederick",
                senderName="NWS Baltimore/Washington MD",
                counties=["Frederick"],
            )
        ],
    )


def test_alerts_endpoint_uses_dependency():
    # Dependency override = FastAPI's version of mocking a service in a
    # Spring controller test. No real network call and no database here.
    # Pass 3: the override target is provide_alerts (the /alerts provider
    # dependency); before Pass 3 it was the raw fetch_md_alerts function.
    app.dependency_overrides[provide_alerts] = fake_provide_alerts
    try:
        response = client.get("/alerts")
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 1
        assert body["area"] == "MD"
        assert body["alerts"][0]["event"] == "Flood Watch"
        # FastAPI serializes Pydantic models by alias, so the JSON key
        # matches the NWS spelling (areaDesc), not the Python name.
        assert body["alerts"][0]["areaDesc"] == "Frederick"
    finally:
        app.dependency_overrides.clear()
