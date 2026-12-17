import re

from bs4 import BeautifulSoup

from src.config import ISLANDS
from src.render.html import render_html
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
    assert [h.get_text() for h in soup.find_all("h2")] == ["Live status", "Other"]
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
