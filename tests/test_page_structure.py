import gzip
import re

from bs4 import BeautifulSoup

from src.config import ISLANDS
from src.render.html import _stylesheet, render_html
from src.scrape.base import render_feed_item
from src.scrape.registry import SCRAPERS

NOW = "2026-12-17T06:09:00-10:00"
KAUAI = ISLANDS["kauai"]


def _provider(pid, **extra):
    return {
        "id": pid,
        "label": f'{pid.title()} (<a href="https://example.com/{pid}">Source</a>)',
        "retrieved_at": "2026-12-17T06:08:00-10:00",
        "html": f"<h3>Inner</h3><p>{pid} body</p>",
        **extra,
    }


def _page(providers=None, sections=KAUAI["sections"], **kwargs):
    if providers is None:
        providers = [_provider(pid) for pid in KAUAI["scrapers"] if pid != "breaking_news"]
    html = render_html("Kauai", providers, NOW, sections=sections, **kwargs)
    return html, BeautifulSoup(html, "lxml")


def test_config_places_every_scraper_exactly_once():
    placed = [m for section in KAUAI["sections"] for m in section["modules"]]
    assert sorted(placed) == sorted(set(KAUAI["scrapers"]) - {"breaking_news"})
    assert set(KAUAI["scrapers"]) <= set(SCRAPERS)
    for section in KAUAI["sections"]:
        assert set(section.get("collapsed", [])) <= set(section["modules"])


def test_modules_follow_section_order():
    _, soup = _page()
    expected = [m for section in KAUAI["sections"] for m in section["modules"]]
    assert [s["id"] for s in soup.select("section.module")] == expected
    assert [h.get_text() for h in soup.find_all("h2")] == [
        s["title"] for s in KAUAI["sections"]
    ]


def test_only_background_modules_start_collapsed():
    _, soup = _page()
    collapsed = {
        s["id"] for s in soup.select("section.module") if s.find("details", recursive=False)
    }
    assert collapsed == {
        "kauai_now",
        "opensky_live",
        "marinetraffic_kauai",
        "ocean_water_quality",
        "info_kauai",
        "time_wheel",
    }
    assert not soup.select("details[open]")


def test_unlisted_module_is_shown_under_other():
    _, soup = _page([_provider("kiuc"), _provider("brand_new")])
    assert [h.get_text() for h in soup.find_all("h2")] == ["Status", "Other"]
    assert soup.find(id="brand_new").get_text()


def test_navigation_targets_exist_and_links_are_not_nested():
    html, soup = _page()
    ids = [tag["id"] for tag in soup.find_all(id=True)]
    assert len(ids) == len(set(ids))
    targets = [a["href"] for a in soup.select("nav a")]
    assert targets
    for target in targets:
        assert target == "digest.txt" or target.removeprefix("#") in ids
    # Parsers repair nested links, so check the markup itself
    for link in re.findall(r"<a\b.*?</a>", html, flags=re.S):
        assert link.count("<a") == 1
    assert "Contacts" in soup.select_one("nav.jump").get_text()


def test_source_link_and_short_time_sit_beside_the_title():
    _, soup = _page([_provider("kiuc"), _provider("att_mobile", retrieved_at="2026-12-16T22:00:00-10:00")])
    module = soup.find(id="kiuc")
    assert module.h3.get_text() == "Kiuc"
    assert module.select_one(".meta").get_text() == "Source · 06:08"
    assert "12-16 22:00" in soup.find(id="att_mobile").select_one(".meta").get_text()


def test_flat_page_without_sections():
    _, soup = _page([_provider("kiuc")], sections=None)
    assert soup.find(id="kiuc")
    assert not soup.find("nav") and not soup.find("h2")


def test_banners_come_before_navigation():
    html, _ = _page(
        [_provider("breaking_news", banner=True, html="<p>Dam alert</p>"), _provider("kiuc"), _provider("info_kauai")],
        event={"active": True, "reasons": ["NWS: Hurricane <Warning>"]},
    )
    assert html.index("Dam alert") < html.index("Event Mode") < html.index("<nav")
    assert "Hurricane &lt;Warning&gt;" in html


def test_page_makes_a_single_request():
    html, soup = _page()
    assert not soup.find_all(["script", "img", "iframe", "source"])
    assert all(link["href"].startswith("data:") for link in soup.find_all("link"))
    assert "@import" not in html and "url(" not in html


def test_stylesheet_stays_small():
    css = _stylesheet()
    assert len(gzip.compress(css.encode(), 9)) < 1850
    assert "/*" not in css and css.count("{") == css.count("}")


def test_timestamps_are_shortened_inside_modules():
    body = "<p>2026-12-17 07:55 HST</p><p>2026-12-14 11:13 HST</p>"
    _, soup = _page([_provider("kiuc", html=body)])
    assert [p.get_text() for p in soup.select("#kiuc > p")] == ["07:55", "12-14 11:13"]


def test_feed_item_escapes_and_keeps_link_out_of_the_summary():
    html = render_feed_item("A <b>", "Body", when="12-16", url="https://e.com/?a=1&b=2", tag="Web")
    summary = BeautifulSoup(html, "lxml").summary
    assert summary.get_text(" ", strip=True) == "12-16 Web A <b>"
    assert not summary.find("a")
    assert 'href="https://e.com/?a=1&amp;b=2"' in html


def test_module_that_never_loaded_gets_a_readable_name():
    _, soup = _page([_provider("att_mobile", label="att_mobile", stale=True)])
    assert soup.select_one("nav.strip b").get_text() == "Att mobile"


def test_page_states_its_age_and_never_claims_to_be_live():
    _, soup = _page()
    assert soup.header.select_one(".meta").get_text() == "As of 2026-12-17 06:09 HST"
    assert not re.search(r"\blive\b", soup.body.get_text(" "), re.I)
