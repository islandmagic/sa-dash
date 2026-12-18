from src.render.text import ascii_fold, digest_state, html_to_text, render_digest, _mobile_summary


def test_ascii_fold_strips_diacritics():
    folded = ascii_fold("Kauaʻi")
    assert folded in {"Kauai", "Kaua'i"}
    assert all(ord(c) < 128 for c in folded)
    assert all(ord(c) < 128 for c in ascii_fold("Hanapēpē — green waste"))
    assert "Hanapepe" in ascii_fold("Hanapēpē")


def test_html_to_text_table_and_details():
    html = """
    <table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>
    <details><summary>Title</summary><div>Body text here</div></details>
    """
    text = html_to_text(html)
    assert "1 | 2" in text or "A | B" in text
    assert "Title" in text
    assert "Body text" in text


def test_render_digest_ordering_and_cap():
    providers = [
        {
            "id": "opensky_live",
            "label": "Air Traffic",
            "html": "<p>should be excluded</p>",
            "text": "excluded",
        },
        {
            "id": "kiuc",
            "label": "Power (KIUC)",
            "html": "<p>outages</p>",
            "text": "Power outages: 100",
        },
        {
            "id": "weather_kauai",
            "label": "Weather",
            "html": "<p>sunny</p>",
            "text": "Weather: sunny\n" + ("x" * 5000),
        },
        {
            "id": "time_wheel",
            "label": "Timezones",
            "html": "<p>skip me</p>",
            "text": "time",
        },
    ]
    digest = render_digest(
        "Kauai",
        providers,
        "2026-10-14T12:00:00-10:00",
        event={"active": True, "reasons": ["test"]},
    )
    assert "EVENT:" in digest
    assert "Power" in digest
    assert "Weather" in digest
    assert "excluded" not in digest.lower() or "Air Traffic" not in digest
    assert "time_wheel" not in digest.lower()
    assert "digest.txt" not in digest
    assert len(digest) <= 12_500


def test_mobile_summary_from_table_skips_header():
    table_text = (
        "Town | Status | Detail\n"
        "Princeville | Degraded | limited\n"
        "Kilauea | OK |\n"
    )
    assert _mobile_summary(table_text) == "Princeville: Degraded; Kilauea: OK"


def test_mobile_summary_keeps_scraper_text():
    assert (
        _mobile_summary("Verizon: Princeville: Degraded; Kilauea: OK")
        == "Verizon: Princeville: Degraded; Kilauea: OK"
    )


def test_digest_includes_mobile_status_not_just_header():
    providers = [
        {
            "id": "verizon_mobile",
            "label": "Verizon Mobile (Verizon)",
            "html": (
                "<table><thead><tr><th>Town</th><th>Status</th><th>Detail</th></tr></thead>"
                "<tbody><tr><td>Princeville</td><td>Degraded</td><td>x</td></tr>"
                "<tr><td>Kilauea</td><td>OK</td><td></td></tr></tbody></table>"
            ),
        },
        {
            "id": "att_mobile",
            "label": "AT&T Mobile (AT&T)",
            "text": "AT&T: Princeville: OK; Kilauea: OK",
            "html": "<p>ignored</p>",
        },
    ]
    digest = render_digest("Kauai", providers, "2026-10-14T12:00:00-10:00")
    assert "Princeville: Degraded" in digest
    assert "Kilauea: OK" in digest
    assert "AT&T: Princeville: OK" in digest
    assert "Town | Status | Detail" not in digest


def _ok(pid, summary="fine", text="all good"):
    return {"id": pid, "label": pid, "text": text, "status": {"level": "ok", "summary": summary}}


def _hurricane():
    """Post-storm state: every module reporting a problem, with long details."""
    return [
        {
            "id": "weather_kauai",
            "text": "NWS (Kilauea):\n- Hurricane Warning until 12-19 06:00\n- Flash Flood Warning until 12-18 18:00\n"
            "Fri: Heavy Rain, wind 50 to 70 mph E, rain 100% / night: Heavy Rain\nSat: Showers / night: Showers",
            "status": {"level": "alert", "summary": "Hurricane Warning +1"},
            "signals": {"alert_events": ["Hurricane Warning", "Flash Flood Warning"]},
        },
        {
            "id": "tropical_outlook",
            "text": "CPHC: Hurricane Kai: 20.1N 158.9W, NW 10 mph, winds 105 mph\nEPAC: No tropical cyclones",
            "status": {"level": "alert", "summary": "Active in Central Pacific"},
        },
        {
            "id": "kiuc",
            "text": "21,400 out of 36,316 (58.9%), longest out 2d\n" + "\n".join(f"Town{i} 900/1000 90%" for i in range(8)),
            "status": {"level": "alert", "summary": "21,400 out"},
        },
        {
            "id": "hidot_status",
            "text": "\n".join(f"- Route {i}: Closed - Downed poles and trees across both lanes near mile {i}." for i in range(12)),
            "status": {"level": "alert", "summary": "12 closures"},
        },
        {
            "id": "kauai_water",
            "text": "\n".join(f"- Area {i} (12-18 08:00): Emergency shutdown until repairs are done." for i in range(8)),
            "status": {"level": "warn", "summary": "8 recent notices"},
        },
        {
            "id": "county_alerts",
            "text": "- Boil water Kapaa: issued (12-18)\n" + "\n".join(f"- 12-18 0{i}:00 Shelter update {i}" for i in range(5)),
            "status": {"level": "warn", "summary": "1 boil-water notice"},
            "status_board": {
                "power_restored_pct": {"key": "power_restored_pct", "value": 41, "label": "41% restored", "at": "2099-01-01T00:00:00-10:00"},
            },
        },
        {"id": "verizon_mobile", "text": "Verizon outage: Lihue, Kapaa, Hanalei", "status": {"level": "alert", "summary": "3 outages"}},
        {"id": "att_mobile", "text": "AT&T degraded: Lihue", "status": {"level": "warn", "summary": "1 degraded"}},
        {"id": "kauai_solid_waste", "text": "\n".join(f"- Site {i}: Closed until further notice." for i in range(5)), "status": {"level": "warn", "summary": "5 sites closed"}},
        {"id": "kauai_recovers", "text": "- Kilauea Temporary Site: closed", "status": {"level": "warn", "summary": "1 debris site closed"}},
    ]


def test_status_block_lists_problems_first_and_groups_ok():
    providers = [
        _ok("kiuc", "12 out"),
        {"id": "hidot_status", "text": "- Route 56: Closed", "status": {"level": "alert", "summary": "1 closure"}},
        _ok("att_mobile", "No outages"),
    ]
    digest = render_digest("Kauai", providers, "2026-12-18T10:00:00-10:00")
    status = digest.split("STATUS\n")[1]
    assert status.startswith("!! Roads: 1 closure\n")
    assert "ok Power, AT&T" in status


def test_ok_modules_have_no_detail_section_but_threats_always_print():
    providers = [
        _ok("kiuc", "12 out", "12 out of 36,316"),
        _ok("weather_kauai", "No hazards", "NWS: - No hazards"),
    ]
    digest = render_digest("Kauai", providers, "2026-12-18T10:00:00-10:00")
    assert "== POWER ==" not in digest
    assert "12 out of 36,316" not in digest
    assert "== THREATS ==" in digest


def test_county_news_prints_when_county_is_ok():
    digest = render_digest(
        "Kauai", [_ok("county_alerts", "No active notices", "- 12-17 16:17 High Surf Warning extended")],
        "2026-12-18T10:00:00-10:00",
    )
    assert "ok County" in digest
    assert "== COUNTY ==\n- 12-17 16:17 High Surf Warning extended" in digest


def test_budget_can_trim_county_but_never_threats(monkeypatch):
    import src.render.text as text

    monkeypatch.setattr(text, "EVENT_TARGET", 900)
    digest = render_digest("Kauai", _hurricane(), "2026-12-18T10:00:00-10:00")
    assert "== THREATS ==" in digest
    assert "== COUNTY ==" not in digest and "county" in digest.split("(trimmed for size: ")[1]


def test_stale_module_shows_unknown_with_age():
    provider = _ok("kiuc", "267 out")
    provider.update(stale=True, retrieved_at="2026-10-14T19:19:00-10:00")
    digest = render_digest("Kauai", [provider], "2026-12-18T10:00:00-10:00")
    assert "?  Power: 267 out, as of 10-14 19:19" in digest
    assert "== POWER ==" in digest


def test_changes_since_last_sent_are_marked():
    previous = {
        "sent_at": "2026-12-17T18:00:00-10:00",
        "statuses": {"kiuc": ["alert", "4,000 out"], "verizon_mobile": ["warn", "2 degraded"]},
        "alert_events": ["Hurricane Warning", "Flood Watch"],
    }
    providers = [
        {"id": "kiuc", "text": "x", "status": {"level": "alert", "summary": "3,100 out"}},
        _ok("verizon_mobile", "No outages"),
        {"id": "weather_kauai", "text": "x", "status": {"level": "alert", "summary": "Hurricane Warning"},
         "signals": {"alert_events": ["Hurricane Warning"]}},
    ]
    digest = render_digest("Kauai", providers, "2026-12-18T10:00:00-10:00", previous=previous)
    assert "STATUS (* = changed since 12-17 18:00)" in digest
    assert "!! Power: 3,100 out *" in digest
    assert "Weather: Hurricane Warning *" in digest  # not in previous statuses
    assert "ok Verizon *" in digest
    assert "CLEARED: Verizon, Flood Watch" in digest


def test_digest_state_round_trip_marks_nothing():
    providers = _hurricane()
    previous = digest_state(providers, "2026-12-18T06:00:00-10:00")
    digest = render_digest("Kauai", providers, "2026-12-18T10:00:00-10:00", previous=previous)
    assert " *" not in digest
    assert "CLEARED" not in digest


def test_hurricane_digest_fits_budget_and_keeps_threats():
    digest = render_digest(
        "Kauai", _hurricane(), "2026-12-18T10:00:00-10:00",
        event={"active": True, "reasons": ["NWS: Hurricane Warning"]},
    )
    assert len(digest) <= 3000
    assert digest.startswith("KAUAI 12-18 10:00 HST | EVENT: NWS: Hurricane Warning\n")
    assert "Hurricane Kai" in digest
    assert "== POWER ==" in digest and "County: 41% restored" in digest
    # Every module still has a status line even when its details were trimmed
    for name in ("Weather", "Tropical", "Power", "Roads", "Water", "County", "Verizon", "AT&T", "Waste", "Debris"):
        assert f" {name}: " in digest


def test_over_budget_drops_lowest_priority_sections(monkeypatch):
    import src.render.text as text

    monkeypatch.setattr(text, "EVENT_TARGET", 1500)
    digest = render_digest("Kauai", _hurricane(), "2026-12-18T10:00:00-10:00")
    assert len(digest) <= 1500
    assert "== THREATS ==" in digest and "== POWER ==" in digest
    assert "== WASTE/DEBRIS ==" not in digest and "== MOBILE ==" not in digest
    assert "(trimmed for size: " in digest and "mobile, waste/debris)" in digest
    assert "!! Verizon: 3 outages" in digest  # status line survives the trim


def test_county_section_gets_a_larger_cap():
    lines = "\n".join(f"- 12-17 0{i}:00 County update number {i} with a fairly long headline here" for i in range(6))
    providers = [{"id": "county_alerts", "text": "- 4 road closure(s) (12-11):\n  Road A\n  Road B\n" + lines,
                  "status": {"level": "warn", "summary": "4 road closures"}}]
    digest = render_digest("Kauai", providers, "2026-12-18T10:00:00-10:00")
    assert "County update number 5" in digest
    assert "\n...\n" not in digest


def test_long_section_is_cut_at_a_line():
    digest = render_digest("Kauai", _hurricane()[3:4], "2026-12-18T10:00:00-10:00")
    roads = digest.split("== ROADS ==\n")[1].split("\n\n")[0].rstrip("\n")
    assert roads.endswith("\n...")
    assert all(line.endswith(".") for line in roads.splitlines()[:-1])


def test_breaking_news_prints_before_status():
    providers = [{"id": "breaking_news", "skip": False, "html": "<p>Shelter open at Kapaa High</p>"}, _ok("kiuc")]
    digest = render_digest("Kauai", providers, "2026-12-18T10:00:00-10:00")
    assert digest.index("== BREAKING ==") < digest.index("STATUS")
    assert "Shelter open at Kapaa High" in digest


def test_full_mode_prints_ok_details():
    digest = render_digest("KIUC", [_ok("kiuc", "12 out", "12 out of 36,316")], "2026-12-18T10:00:00-10:00", full=True)
    assert "12 out of 36,316" in digest
