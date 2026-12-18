"""Scraper-side digest text: each module keeps only what a radio reader needs."""

import datetime as dt

from src.scrape.county_alerts import _digest_text as county_text
from src.scrape.hidot_status import _digest_lines as hdot_lines
from src.scrape.kauai_recovers import upcoming_food
from src.scrape.kauai_water import _digest_text as water_text
from src.scrape.kiuc import _digest_lines as kiuc_lines
from src.scrape.kiuc import _parse_ts
from src.scrape.status import HST, county_status, recovery_status, town_digest, waste_status
from src.scrape.tropical_outlook import _digest_lines as tropical_lines
from src.scrape.tropical_outlook import outlook_digest

NOW = dt.datetime(2026, 12, 18, 10, 0, tzinfo=HST)

TWO = (
    "000<br />ACPN50 PHFO 142329<br />TWOCP <br /><br />Tropical Weather Outlook<br />"
    "NWS Central Pacific Hurricane Center Honolulu HI<br />200 PM HST Wed Oct 14 2026<br /><br />"
    "For the central North Pacific...between 140W and 180W:<br /><br />"
    "Active Systems:<br />The National Hurricane Center is issuing advisories on Hurricane<br />"
    "Simon, far away.<br /><br />"
    "Southeast of Hawaii:<br />A trough is producing showers.<br />"
    "* Formation chance through 48 hours...low...10 percent.<br />"
    "* Formation chance through 7 days...medium...40 percent.<br /><br />$$<br />Forecaster Gibbs"
)


def test_outlook_drops_product_header_and_compresses_chances():
    text = outlook_digest(TWO)
    assert "ACPN50" not in text and "Forecaster" not in text and "Simon" not in text
    assert "48h low 10%." in text and "7d medium 40%." in text
    assert text.startswith("Southeast of Hawaii:")


def test_epac_storms_only_named_when_west_of_130w():
    def storm(name, lon):
        return {
            "title": f"Summary for Hurricane {name} (EP1/EP012026)",
            "summary": f"As of 2 PM the center of {name} was located near 15.0, {lon} "
            "with movement W at 12 mph. ... maximum sustained winds of about 90 mph.",
        }

    lines = tropical_lines("Eastern Pacific (NHC)", [storm("Near", -135.5), storm("Far", -105.0)], None)
    assert lines == ["EPAC: Hurricane Near: 15.0N 135.5W, W 12 mph, winds 90 mph", "EPAC: 1 more active east of 130W"]


def test_power_lists_only_towns_out_sorted_with_longest_outage():
    rows = [
        ("96714", "Hanalei", 0, 900, 0.0),
        ("96746", "Kapaa", 10, 8810, 0.1),
        ("96796", "Waimea", 122, 1077, 11.3),
    ]
    updated = _parse_ts(1797090676000)
    started = 1797090676000 - 50 * 3600 * 1000
    lines = kiuc_lines(rows, [{"timeOff": started, "planned": False}], 132, 36316, updated)
    assert lines == ["132 out of 36,316 (0.4%), longest out 2d", "Waimea 122/1077 11%", "Kapaa 10/8810 0%"]


def test_roads_skip_open_routes_and_old_news():
    rows = [
        {"facility": "Route 56", "status": "Closed", "notes": "Landslide at mile 5. Crews on site."},
        {"facility": "Nawiliwili", "status": "Open", "notes": "Normal."},
    ]
    news = [
        {"title": "New closure", "published": "2026-12-17 08:00 HST"},
        {"title": "Old closure", "published": "2026-11-01 08:00 HST"},
    ]
    assert hdot_lines(rows, news, now=NOW) == [
        "- Route 56: Closed",
        "  Landslide at mile 5.",
        "- New closure (12-17 08:00)",
    ]
    assert hdot_lines([rows[1]], [], now=NOW) == ["HDOT: all routes and harbors open"]


def test_water_keeps_recent_unrestored_notices():
    items = [
        {"title": "KEKAHA - Kaniaulono Place", "published_date": "2026-12-17 12:29 HST",
         "summary": "12:30 p.m. 12-17-2026 KEKAHA - Emergency shutdown until approximately 3 p.m. Crews are repairing."},
        {"title": "ELEELE", "published_date": "2026-12-17 09:00 HST", "summary": "Water service has been restored."},
        {"title": "OLD", "published_date": "2026-12-01 09:00 HST", "summary": "Leak reported."},
    ]
    assert water_text(items, now=NOW) == (
        "- KEKAHA - Kaniaulono Place (12-17 12:29): Emergency shutdown until approximately 3 p.m."
    )


def test_food_distribution_keeps_today_and_later():
    food = "Monday, December 15\nOld site\nFriday, December 18\nHale Lihu'e\n4:00 p.m.\nPlease bring bags."
    assert upcoming_food(food, now=NOW) == ["Fri 12-18: Hale Lihu'e, 4:00 p.m."]


def test_county_prints_board_values_and_emergency_news_only():
    board = {
        "road_closures": {"value": ["Kuhio Hwy at Hanalei Bridge", "Waimea Canyon Dr"],
                          "label": "2 road closure(s)", "at": "2026-12-17T20:00:00+00:00"},
        "boil_water:kapaa": {"value": "issued", "label": "Boil water Kapaa: issued", "at": "2026-12-17T20:00:00+00:00"},
        "boil_water:lihue": {"value": "canceled", "label": "Boil water Lihue: canceled", "at": "2026-12-17T20:00:00+00:00"},
        "power_restored_pct": {"value": 60, "label": "60% restored", "at": "2026-12-17T20:00:00+00:00"},
    }
    entries = [
        {"source": "GD-PIO", "glance": [], "title": "Shelters open at Kapaa High", "date": "2026-12-17", "time": "10:00"},
        {"source": "GD-PIO", "glance": [], "title": "Council recognizes bowler", "date": "2026-12-17", "time": "09:00"},
        {"source": "GD-PIO", "glance": [], "title": "Officials advise no swimming on north shores", "date": "2026-12-17", "time": "08:00"},
        {"source": "GD-PIO", "glance": [], "title": "KPD's 104th Recruit Class Graduates Eight", "date": "2026-12-17", "time": "07:00"},
    ]
    text = county_text(board, entries, [])
    assert "Kuhio Hwy at Hanalei Bridge" in text
    assert "Boil water Kapaa: issued" in text
    assert "Lihue" not in text  # canceled
    assert "60% restored" not in text  # shown in the power section
    assert "Shelters open" in text and "no swimming" in text
    assert "bowler" not in text and "Recruit" not in text


def test_county_keeps_six_news_items():
    entries = [
        {"source": "GD-PIO", "glance": [], "title": f"Update {i}", "date": "2026-12-17", "time": f"0{i}:00"}
        for i in range(8)
    ]
    assert county_text({}, entries, []).count("Update ") == 6


def test_county_status_ignores_old_and_lifted_facts():
    old = {"road_closures": {"value": ["x"], "at": "2026-11-01T00:00:00+00:00"}}
    assert county_status(old, has_data=True, now=NOW)["level"] == "ok"
    boil = {"boil_water:kapaa": {"value": "issued", "at": "2026-12-17T00:00:00+00:00"}}
    assert county_status(boil, has_data=True, now=NOW) == {"level": "warn", "summary": "1 boil-water notice"}
    assert county_status({}, has_data=False)["level"] == "unknown"


def test_service_statuses():
    assert waste_status([{"status": "All services available."}])["level"] == "ok"
    assert waste_status([{"status": "Closed today."}, {"status": "Green waste only."}])["summary"] == "1 site closed"
    assert waste_status([])["level"] == "unknown"
    assert recovery_status([{"status": "closed"}, {"status": "open"}])["summary"] == "1 site closed"


def test_town_digest_names_only_problem_towns():
    rows = [
        {"town": "Lihue", "status": "Outage", "etr": "12-19 18:00"},
        {"town": "Kapaa", "status": "Degraded"},
        {"town": "Hanalei", "status": "OK"},
    ]
    assert town_digest("Verizon", rows) == "Verizon outage: Lihue (ETR 12-19 18:00); degraded: Kapaa"
    assert town_digest("AT&T", rows[2:]) == "AT&T: all OK"


def test_unreadable_waste_sites_are_unknown_not_limited():
    rows = [{"status": "Status unavailable."}, {"status": "All services available."}]
    assert waste_status(rows) == {"level": "unknown", "summary": "1 site unreadable"}


def test_roads_drop_urls_and_long_status_text():
    url = "https://hidot.hawaii.gov/blog/x/?fbclid=" + "y" * 150
    rows = [{"facility": "Route 56", "status": f"Bridge closed nightly 8 p.m. to 5 a.m. Details: {url} More text.", "notes": ""}]
    assert hdot_lines(rows, [], now=NOW) == ["- Route 56: Bridge closed nightly 8 p.m. to 5 a.m."]
