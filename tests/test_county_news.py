"""Matching uses real email subjects and kauai.gov titles from December 2026."""

import pytest

import src.scrape.county_alerts as county
from src.mail.match import nr_line, release_date, release_title, same_title, title_score

SURF_16 = "NR 12-16-26 (High Surf Warning in effect for Kaua‘i and Ni‘ihau extended through Friday 6 a.m.)"
SURF_15 = "NR 12-15-26 (High Surf Warning in effect for Kaua‘i and Ni‘ihau Wednesday 12 a.m. through Thursday 6 a.m.)"
WATER_14 = "DOW NR 12-14-2026 (REMINDER: Scheduled water service shutdown on Mahimahi Road in Hanalei on Dec.15)"
WATER_10 = "DOW NR 12-10-2026 (Scheduled water service shutdown on Mahimahi Road in Hanalei on Dec.15)"

WEB_SURF_16 = "High Surf Warning in effect for Kaua‘i extended through Friday 6 a.m."
WEB_SWIM_16 = "Officials advise no swimming on north-facing shores"
WEB_SURF_15 = "High Surf Warning for Kaua‘i Wednesday 12 a.m. to Thursday 6 a.m."
WEB_WATER_14 = "REMINDER: Scheduled water service shutdown on Mahimahi Rd. on Dec. 15"
WEB_WATER_10 = "Scheduled water service shutdown on Mahimahi Road on Dec. 15"


def _email(subject, date, family="GD-PIO", **extra):
    return {
        "message_id": f"<{subject}-{date}>",
        "family": family,
        "subject": subject,
        "date": date,
        "body": f"Body of {subject}",
        **extra,
    }


def _release(title, day):
    slug = title.replace(" ", "-")
    return {
        "title": title,
        "url": f"https://www.kauai.gov/County-Press-Releases/{slug}",
        "published": f"2026-12-{day} 00:00 HST",
    }


EMAILS = [
    _email(SURF_16, "2026-12-17T01:54:26+00:00"),
    _email(SURF_15, "2026-12-16T05:02:35+00:00"),
    _email(WATER_14, "2026-12-14T19:36:25+00:00", "GD-DOW"),
    _email(WATER_10, "2026-12-10T22:50:35+00:00", "GD-DOW"),
]
LISTING = [
    _release(WEB_SURF_16, 16),
    _release(WEB_SWIM_16, 16),
    _release(WEB_SURF_15, 15),
    _release(WEB_WATER_14, 14),
    _release(WEB_WATER_10, 10),
]


@pytest.fixture
def run(monkeypatch):
    """Run scrape() with fake sources; returns (result, saved caches, fetched urls)."""

    def _run(emails=(), listing=(), bodies=None, mail=True, cached=None):
        saved, fetched = [], []

        def mailbox():
            if isinstance(emails, Exception):
                raise emails
            return list(emails), []

        def website():
            if isinstance(listing, Exception):
                raise listing
            return list(listing)

        def body(url):
            fetched.append(url)
            return (bodies or {}).get(url, "Release text.")

        monkeypatch.setattr(county, "mail_configured", lambda: mail)
        monkeypatch.setattr(county, "_read_mailbox", mailbox)
        monkeypatch.setattr(county, "fetch_listing", website)
        monkeypatch.setattr(county, "fetch_release_body", body)
        monkeypatch.setattr(county, "load_cache", lambda *a: cached)
        monkeypatch.setattr(county, "save_cache", lambda *a: saved.append(a[-1]))
        return county.scrape(), saved, fetched

    return _run


def _titles(result):
    lines = result["text"].split("Recent county news:\n")[1].splitlines()
    return [line.split("] ", 1)[1] for line in lines if "] " in line]


def test_release_date_and_title():
    assert release_date(WATER_14) == release_date("NR 12-14-26 (x)") == "2026-12-14"
    assert release_date("Flash Flood Warning") == ""
    assert release_title(SURF_16).startswith("High Surf Warning in effect")
    assert release_title("10-28-26 (Kapaʻa DMV reopens Nov. 4)") == "Kapaʻa DMV reopens Nov. 4"
    assert release_title("CORRECTION: NR 12-04-26 (Mayor)") == "CORRECTION: Mayor"
    assert release_title("Flash Flood Warning") == "Flash Flood Warning"
    assert release_title("NR 12-16-26 Kauai County Council recognizes") == "Kauai County Council recognizes"


def test_nr_line_reads_full_title():
    assert nr_line("Text.\n\nNR 12-16-26 (Officials advise no swimming)") == (
        "2026-12-16",
        "Officials advise no swimming",
    )
    assert nr_line("No number here") == ("", "")


def test_real_pairs_score_and_different_releases_do_not():
    assert title_score(WEB_SURF_16, release_title(SURF_16))
    assert title_score(WEB_SURF_15, release_title(SURF_15))
    assert title_score(WEB_WATER_14, release_title(WATER_14))
    assert not title_score(WEB_SWIM_16, release_title(SURF_16))


@pytest.mark.parametrize(
    "a, b",
    [
        ("Boil water notice issued for Kīlauea", "Boil water notice issued for Kalāheo"),
        ("Boil water notice for Kīlauea", "Boil water notice canceled for Kīlauea"),
        ("Kūhiō Highway near Hanalei Bridge closed", "Kūhiō Highway near Hanalei Bridge open"),
    ],
)
def test_similar_titles_with_different_meaning_never_match(a, b):
    assert title_score(a, b) == 0
    assert not same_title(a, b)


def test_merges_email_and_website_copies(run):
    result, _, fetched = run(EMAILS, LISTING)
    assert _titles(result) == [
        release_title(SURF_16),
        WEB_SWIM_16,
        release_title(SURF_15),
        release_title(WATER_14),
    ]
    # Merged items link to the website; only the unmatched release is downloaded
    assert _release(WEB_SURF_16, 16)["url"] in result["html"]
    assert fetched == [_release(WEB_SWIM_16, 16)["url"]]
    assert result["error"] is None


def test_two_emails_sharing_an_nr_number_are_both_kept(run):
    other = _email("NR 12-16-26 (Housing Agency accepting applications)", "2026-12-16T20:00:00+00:00")
    result, _, _ = run([EMAILS[0], other], [])
    assert len(_titles(result)) == 2


def test_unnumbered_alerts_with_the_same_subject_are_both_kept(run):
    alerts = [
        _email("Flash Flood Warning", f"2026-12-{day}T20:00:00+00:00", "EB-AlertKauai")
        for day in (12, 15)
    ]
    result, _, _ = run(alerts, [])
    assert _titles(result) == ["Flash Flood Warning"] * 2


def test_revision_replaces_same_day_release(run):
    first = _email("NR 12-16-26 (County announces holiday closures)", "2026-12-16T20:00:00+00:00")
    revised = _email(
        "Revision: NR 12-16-26 (County announces updated holiday closures)",
        "2026-12-16T22:00:00+00:00",
        headline={"revision": True},
    )
    result, _, _ = run([first, revised], [])
    assert _titles(result) == ["Revision: County announces updated holiday closures"]


def test_full_title_in_release_text_finds_the_email(run):
    release = _release("Swim advisory", 16)
    email = _email(
        "NR 12-16-26 (Officials advise no swimming on north-facing shores)",
        "2026-12-16T20:00:00+00:00",
    )
    text = "Text.\n\nNR 12-16-26 (Officials advise no swimming on north-facing shores)"
    result, _, _ = run([email], [release], bodies={release["url"]: text})
    assert _titles(result) == [WEB_SWIM_16]
    assert release["url"] in result["html"]


def test_times_are_hst(run):
    result, _, _ = run([EMAILS[0]], [])
    assert "12-16 15:54" in result["html"]


def test_website_failure_keeps_emails(run):
    result, _, _ = run(EMAILS[:1], RuntimeError("down"))
    assert _titles(result) == [release_title(SURF_16)]
    assert "press releases unavailable" in result["error"]
    assert result["stale"] is False


def test_mail_failure_keeps_saved_emails_and_website(run):
    cached = {"items": EMAILS[:1]}
    result, saved, _ = run(RuntimeError("imap"), LISTING[:2], cached=cached)
    assert _titles(result) == [release_title(SURF_16), WEB_SWIM_16]
    assert "Email check failed" in result["error"]
    assert saved[0]["items"] == EMAILS[:1]


def test_both_sources_failing_is_stale(run):
    result, _, _ = run(RuntimeError("a"), RuntimeError("b"), cached={"items": EMAILS[:1]})
    assert result["stale"] is True


def test_no_mailbox_shows_website_only_and_keeps_saved_cache(run):
    result, saved, _ = run(EMAILS, LISTING[:2], mail=False)
    assert _titles(result) == [WEB_SURF_16, WEB_SWIM_16]
    assert saved == []


def test_saved_release_text_is_reused(run):
    url = LISTING[1]["url"]
    result, _, fetched = run([], LISTING[1:2], cached={"release_bodies": {url: "Saved text."}})
    assert fetched == []
    assert "Saved text." in result["html"]
