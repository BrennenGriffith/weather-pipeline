import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app
from app.services.nws import request_md_alerts


def request_alerts_with(handler):
    """Run the endpoint against a fake upstream HTTP server.

    Pass 3: provide_alerts calls fetch_md_alerts internally, so the fake
    is installed by patching the function where main.py looks it up
    (app.main.fetch_md_alerts). Test cases and assertions are unchanged
    from Pass 2; only the injection point moved.
    """
    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await request_md_alerts(client)

    original = main_module.fetch_md_alerts
    main_module.fetch_md_alerts = fetch
    try:
        with TestClient(app) as client:
            return client.get("/alerts")
    finally:
        main_module.fetch_md_alerts = original


def test_nws_request_and_response():
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/alerts/active"
        assert request.url.params["area"] == "MD"
        assert request.headers["Accept"] == "application/geo+json"
        assert request.headers["User-Agent"]
        # Pass 3: status "Actual" added — /alerts now excludes non-Actual
        # alerts by default, so a status-less fixture would be filtered.
        return httpx.Response(200, json={"features": [
            {"properties": {"id": "test-1", "event": "Flood Watch",
                            "status": "Actual"}}
        ]})

    response = request_alerts_with(handler)
    assert response.status_code == 200
    assert response.json()["alerts"][0]["id"] == "test-1"


@pytest.mark.parametrize("upstream_response", [
    httpx.Response(503, text="Upstream internal details"),
    httpx.Response(200, text="Not JSON"),
    httpx.Response(200, json={"features": None}),
    httpx.Response(200, json={"features": [{"properties": []}]}),
    httpx.Response(200, json={"features": [
        {"properties": {"id": "test-1", "expires": "invalid-date"}}
    ]}),
])
def test_invalid_upstream_returns_502(upstream_response):
    response = request_alerts_with(lambda request: upstream_response)
    assert response.status_code == 502
    assert response.json() == {"detail": "National Weather Service request failed"}


def test_upstream_timeout_returns_502():
    def handler(request):
        raise httpx.ReadTimeout("Internal upstream detail", request=request)

    response = request_alerts_with(handler)
    assert response.status_code == 502
    assert response.json() == {"detail": "National Weather Service request failed"}
