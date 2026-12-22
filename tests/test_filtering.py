"""Pass 3: geocode parsing + county / test-alert filtering (in-memory path)."""
from app.services.nws import filter_alerts, parse_alerts

PAYLOAD = {
    "type": "FeatureCollection",
    "features": [
        {
            "properties": {
                "id": "a1",
                "event": "Coastal Flood Watch",
                "status": "Actual",
                "severity": "Moderate",
                "areaDesc": "Montgomery; Frederick",
                "geocode": {"SAME": ["024031", "024021"], "UGC": ["MDC031", "MDC021"]},
                "effective": "2026-12-22T10:00:00+00:00",
            }
        },
        {
            "properties": {
                "id": "a2",
                "event": "Test Message",
                "status": "Test",
                "areaDesc": "Montgomery",
                "geocode": {"SAME": ["024031"], "UGC": ["MDC031"]},
                "effective": "2026-12-22T10:00:00+00:00",
            }
        },
    ],
}


def alerts():
    return parse_alerts(PAYLOAD)


def test_parse_extracts_counties_and_codes():
    a = alerts()[0]
    assert a.counties == ["Montgomery", "Frederick"]
    assert a.same_codes == ["024031", "024021"]
    assert a.ugc_codes == ["MDC031", "MDC021"]


def test_test_alerts_excluded_by_default():
    result = filter_alerts(alerts())
    assert [a.id for a in result] == ["a1"]
    result_all = filter_alerts(alerts(), include_test=True)
    assert [a.id for a in result_all] == ["a1", "a2"]


def test_county_filter_is_exact_not_substring():
    assert [a.id for a in filter_alerts(alerts(), county="montgomery")] == ["a1"]
    assert [a.id for a in filter_alerts(alerts(), county="Frederick")] == ["a1"]
    # A substring of a county name must NOT match — this is the rule from
    # the handoff (no substring matching over area descriptions).
    assert filter_alerts(alerts(), county="Mont") == []
    assert filter_alerts(alerts(), county="Montgomery County") == []


def test_county_code_filter_uses_geocodes():
    assert [a.id for a in filter_alerts(alerts(), county_code="MDC021")] == ["a1"]
    assert [a.id for a in filter_alerts(alerts(), county_code="024031")] == ["a1"]
    assert filter_alerts(alerts(), county_code="MDC999") == []
