import datetime as dt
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

import src.scrape.weather_kauai as weather
from src.render.html import render_html
from src.scrape.status import (
    power_status,
    rivers_status,
    roads_status,
    town_status,
    tropical_status,
    water_status,
    weather_status,
)

HST = dt.timezone(dt.timedelta(hours=-10))
NOW = dt.datetime(2026, 12, 17, 6, 9, tzinfo=HST)


@pytest.mark.parametrize(
    "events, level, summary",
    [
        ([], "ok", "80°F, no hazards"),
        (["High Surf Warning"], "warn", "High Surf Warning"),
        (["Wind Advisory"], "warn", "Wind Advisory"),
        (["Flood Watch"], "warn", "Flood Watch"),
        (["High Surf Warning", "Flash Flood Warning"], "alert", "Flash Flood Warning +1"),
        (["Tsunami Watch"], "alert", "Tsunami Watch"),
        (None, "unknown", "Alerts unavailable"),
    ],
)
def test_weather(events, level, summary):
    assert weather_status(events, "80°F") == {"level": level, "summary": summary}


def test_tropical():
    assert tropical_status(True, False)["level"] == "alert"
    assert tropical_status(False, True)["level"] == "warn"
    assert tropical_status(False, False)["level"] == "ok"
    assert tropical_status(False, False, has_data=False)["level"] == "unknown"


def test_power():
    fresh = NOW - dt.timedelta(minutes=20)
    assert power_status(17, 36000, 1800, fresh, NOW) == {"level": "ok", "summary": "17 out"}
    assert power_status(500, 36000, 1800, fresh, NOW)["level"] == "warn"
    assert power_status(1800, 36000, 1800, fresh, NOW)["level"] == "alert"
    assert power_status(0, 0, 1500, fresh, NOW)["level"] == "unknown"
    assert power_status(17, 36000, 1800, None, NOW)["level"] == "unknown"


def test_power_reading_hours_old_is_not_ok():
    old = dt.datetime(2026, 12, 16, 22, 0, tzinfo=HST)
    assert power_status(17, 36000, 1800, old, NOW) == {
        "level": "unknown",
        "summary": "17 out at 12-16 22:00",
    }


def test_water():
    restored = {"summary": "Water service has been restored.", "published_date": "2026-12-16 11:13 HST"}
    active = {"summary": "Emergency shutdown.", "published_date": "2026-12-16 11:13 HST"}
    old = {"summary": "Emergency shutdown.", "published_date": "2026-12-07 11:54 HST"}
    undated = {"summary": "Emergency shutdown.", "published_date": None}
    assert water_status([restored, old], NOW)["level"] == "ok"
    assert water_status([restored, active], NOW) == {"level": "warn", "summary": "1 recent notice"}
    assert water_status([undated], NOW)["level"] == "warn"
    assert water_status([], NOW)["level"] == "unknown"


def test_towns():
    def rows(*states):
        return [{"status": s} for s in states]

    assert town_status(rows("OK", "OK"))["level"] == "ok"
    assert town_status(rows("OK", "Degraded"))["level"] == "warn"
    assert town_status(rows("Outage", "Degraded", "Degraded")) == {
        "level": "alert",
        "summary": "1 outage, 2 degraded",
    }
    assert town_status(rows("OK", "Unknown"))["level"] == "unknown"
    assert town_status([])["level"] == "unknown"


def test_roads():
    assert roads_status(["status-green"])["level"] == "ok"
    assert roads_status(["status-green", "status-yellow"])["level"] == "warn"
    assert roads_status(["status-red", "status-yellow"]) == {"level": "alert", "summary": "1 closure"}
    assert roads_status(["status-green", ""])["level"] == "unknown"
    assert roads_status([])["level"] == "unknown"


def test_rivers():
    assert rivers_status([None, "Minor"], True)["level"] == "warn"
    assert rivers_status(["Minor", "Major"], True)["level"] == "alert"
    assert rivers_status([None], True)["level"] == "ok"
    assert rivers_status([], False)["level"] == "unknown"


def test_failed_hazard_request_is_not_reported_as_all_clear():
    period = {"name": "Today", "isDaytime": True, "temperature": 80, "temperatureUnit": "F"}

    def fake_json(url, *args, **kwargs):
        if url == weather.POINTS_URL:
            return {"properties": {"forecast": "forecast-url"}}
        if url == "forecast-url":
            return {"properties": {"periods": [period]}}
        raise RuntimeError("down")

    with (
        patch.object(weather, "fetch_json", side_effect=fake_json),
        patch.object(weather, "_build_station_block", return_value=""),
        patch.object(weather, "build_rainfall_details", return_value=("", [])),
    ):
        result = weather.scrape()
    assert result["status"]["level"] == "unknown"
    assert "No active hazards" not in result["html"] + result["text"]
    assert "unavailable" in result["html"] and "unavailable" in result["text"]


SECTIONS = [{"title": "Live", "strip": True, "modules": ["kiuc"]}]


def _tile(**provider):
    page = render_html(
        "Kauai", [{"id": "kiuc", "label": "Power", **provider}], NOW.isoformat(), sections=SECTIONS
    )
    tile = BeautifulSoup(page, "lxml").select_one("nav.strip a")
    return tile["class"][0], tile.span.get_text()


def test_tile_levels():
    ok = {"level": "ok", "summary": "17 out"}
    assert _tile(status=ok) == ("lv-ok", "17 out")
    assert _tile(status=ok, stale=True) == ("lv-unknown", "17 out (stale)")
    assert _tile(status={"level": "alert", "summary": "9,000 out"}, stale=True) == (
        "lv-alert",
        "9,000 out (stale)",
    )
    assert _tile() == ("lv-unknown", "No data")
    assert _tile(stale=True, error="Fetch failed") == ("lv-unknown", "No data")
