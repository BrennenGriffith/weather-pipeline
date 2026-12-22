from app.services.nws import parse_alerts

SAMPLE = {
    "type": "FeatureCollection",
    "features": [
        {
            "id": "https://api.weather.gov/alerts/test-1",
            "type": "Feature",
            "geometry": None,
            "properties": {
                "id": "test-1",
                "event": "Winter Storm Warning",
                "severity": "Severe",
                "certainty": "Likely",
                "urgency": "Expected",
                "status": "Actual",
                "headline": "Winter Storm Warning issued for Montgomery County",
                "description": "Heavy snow expected.",
                "instruction": "Avoid travel if possible.",
                "areaDesc": "Montgomery",
                "senderName": "NWS Baltimore/Washington MD",
                "effective": "2026-12-22T10:00:00+00:00",
                "expires": "2026-12-22T22:00:00+00:00",
                "ends": None,
            },
        },
        # A feature with no id should be skipped, not crash parsing
        {"type": "Feature", "properties": {}},
    ],
}


def test_parse_alerts_extracts_fields():
    alerts = parse_alerts(SAMPLE)
    assert len(alerts) == 1
    a = alerts[0]
    assert a.id == "test-1"
    assert a.event == "Winter Storm Warning"
    assert a.severity == "Severe"
    assert a.area_desc == "Montgomery"


def test_parse_alerts_empty():
    assert parse_alerts({"features": []}) == []
    assert parse_alerts({}) == []
