"""County news: alert emails merged with the press releases on kauai.gov."""

from __future__ import annotations

import datetime as dt
import html as html_module
import os
import re
from pathlib import Path

from src.mail.client import fetch_since, mail_configured
from src.mail.match import (
    HST,
    nr_line,
    release_date,
    release_title,
    same_title,
    title_score,
    title_words,
)
from src.mail.parse import (
    is_owner_message,
    merge_status_board,
    parse_message,
    render_status_board_html,
    sender_allowed,
)
from src.scrape.base import now_iso, render_feed_item, short_hst
from src.scrape.cache import load_cache, save_cache
from src.scrape.status import active_board, county_status
from src.scrape.kauai_county_press import LISTING_URL, fetch_listing, fetch_release_body

DEFAULT_SENDERS = (
    "govdelivery.com",
    "everbridge.net",
    "kauai.gov",
    "kauaiwater.org",
    "kiuc.coop",
)
MAX_ITEMS = 20  # emails kept in the committed cache
MAX_SHOWN = 12
BODY_CAP = 2500
_REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = _REPO_ROOT / "data" / "cache"
LABEL = f'County News &amp; Alerts (<a href="{LISTING_URL}">Kauai County</a>)'

BADGES = {
    "GD-PIO": "County",
    "GD-DOW": "Water",
    "GD-KPD": "Police",
    "EB-KIUC": "KIUC",
    "EB-DOW": "Water",
    "EB-AlertKauai": "Alert",
    "WEB": "Web",
}


def _allow_list() -> list[str]:
    raw = os.environ.get("ALERT_SENDERS") or ""
    if raw.strip():
        return [t.strip() for t in raw.split(",") if t.strip()]
    return list(DEFAULT_SENDERS)


def _owner_from() -> str | None:
    return (os.environ.get("MAIL_OWNER_FROM") or "").strip() or None


def _dedupe_merge(existing: list[dict], new_items: list[dict]) -> list[dict]:
    """Newest copy of each message. Repeats across messages are folded for display only."""
    by_id: dict[str, dict] = {}
    for item in existing + new_items:
        mid = item.get("message_id") or ""
        if not mid:
            continue
        prev = by_id.get(mid)
        if prev is None or (item.get("date") or "") >= (prev.get("date") or ""):
            by_id[mid] = item
    merged = sorted(by_id.values(), key=lambda x: x.get("date") or "", reverse=True)
    return merged[:MAX_ITEMS]


def _hst(iso: str | None) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(str(iso or ""))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(HST)


def _email_entry(item: dict) -> dict:
    subject = item.get("subject") or "Alert"
    sent = _hst(item.get("date"))
    web = item.get("web_url") or ""
    return {
        "source": item.get("family") or "",
        "title": release_title(subject),
        "nr_date": release_date(subject),
        "date": sent.date().isoformat() if sent else "",
        "time": sent.strftime("%H:%M") if sent else "",
        "revision": bool((item.get("headline") or {}).get("revision")),
        "topics": [t for t in item.get("topics") or [] if t != "other"],
        "glance": item.get("glance") or [],
        "body": item.get("body") or "",
        # A bulletin id of "0" is a truncated link
        "url": "" if web.endswith("/bulletins/0") else web,
    }


def _fold_repeats(entries: list[dict]) -> list[dict]:
    """Drop releases that a newer one repeats (reminder) or replaces (revision).

    Only numbered releases are folded. Subjects such as "Flash Flood Warning"
    are reused for unrelated alerts.
    """
    kept: list[dict] = []
    for entry in sorted(entries, key=_sort_key, reverse=True):
        newer = next((k for k in kept if _repeats(k, entry)), None)
        if newer is None:
            kept.append(entry)
        elif not newer["url"]:
            newer["url"] = entry["url"]
    return kept


def _repeats(newer: dict, older: dict) -> bool:
    if not (newer["nr_date"] and older["nr_date"]):
        return False
    if same_title(newer["title"], older["title"]):
        return True
    return bool(
        newer["revision"]
        and newer["nr_date"] == older["nr_date"]
        and title_score(newer["title"], older["title"])
    )


def _sort_key(entry: dict) -> tuple[str, str]:
    return entry["date"], entry["time"]


def _pair(releases: list[dict], entries: list[dict]) -> list[dict]:
    """Link each release to its best email match, one to one. Returns the unmatched."""
    scored = []
    for r_index, release in enumerate(releases):
        for e_index, entry in enumerate(entries):
            if entry.get("linked") or not release["date"]:
                continue
            if release["date"] != (entry["nr_date"] or entry["date"]):
                continue
            score = title_score(release["title"], entry["title"])
            if score:
                scored.append((score, r_index, e_index))
    matched: set[int] = set()
    for _, r_index, e_index in sorted(scored, reverse=True):
        if r_index in matched or entries[e_index].get("linked"):
            continue
        matched.add(r_index)
        entries[e_index]["url"] = releases[r_index]["url"]
        entries[e_index]["linked"] = True
    return [r for i, r in enumerate(releases) if i not in matched]


def _merge_releases(
    entries: list[dict], listing: list[dict], cached_bodies: dict[str, str]
) -> tuple[list[dict], dict[str, str]]:
    """Add kauai.gov releases that no email covers. Returns (entries, bodies fetched)."""
    releases = [
        {"title": r["title"], "url": r["url"], "date": (r.get("published") or "")[:10]}
        for r in listing
    ]
    bodies: dict[str, str] = {}
    unmatched = _pair(releases, entries)
    for release in unmatched:
        url = release["url"]
        body = cached_bodies.get(url) or fetch_release_body(url)[:BODY_CAP]
        if body:
            bodies[url] = body
        release["body"] = body
        release["short_title"] = release["title"]
        # The closing NR line carries the same full title as the email subject
        nr_date, full_title = nr_line(body)
        if nr_date:
            release["date"], release["title"] = nr_date, full_title

    web_entries = [
        {
            "source": "WEB",
            "title": release["short_title"],
            "nr_date": release["date"],
            "date": release["date"],
            "time": "",
            "revision": False,
            "topics": [],
            "glance": [],
            "body": release["body"],
            "url": release["url"],
        }
        for release in _pair(unmatched, entries)
    ]
    return entries + web_entries, bodies


def _badge(entry: dict) -> str:
    return BADGES.get(entry["source"], entry["source"] or "Alert")


def _when(entry: dict) -> str:
    return f"{entry['date'][5:]} {entry['time']}".strip()


def _clean_body(entry: dict) -> str:
    """Body text without email emphasis marks or a first line repeating the title."""
    text = re.sub(r"\r\n?", "\n", entry["body"])
    text = re.sub(r"^[ \t]*\*[ \t]+", "• ", text, flags=re.M).replace("*", "")
    text = re.sub(r"\n[ \t]*(?:\n[ \t]*)+", "\n\n", text).strip()
    first, _, rest = text.partition("\n\n")
    if rest and title_words(first) == title_words(entry["title"]):
        text = rest
    return text[:BODY_CAP]


def _render_entries(entries: list[dict]) -> str:
    blocks: list[str] = []
    for entry in entries:
        glance_html = ""
        if entry["glance"]:
            lis = "".join(f"<li>{html_module.escape(g)}</li>" for g in entry["glance"])
            glance_html = f"<p><strong>At a glance</strong></p><ul>{lis}</ul>"
        body = html_module.escape(_clean_body(entry)).replace("\n", "<br>")
        blocks.append(
            render_feed_item(
                entry["title"],
                glance_html + (body or "Text unavailable."),
                when=_when(entry),
                url=entry["url"],
                tag=_badge(entry),
                note=", ".join(entry["topics"]),
            )
        )
    return "".join(blocks) if blocks else "<p>No recent county news.</p>"


# Routine civic news left out of the radio digest. A deny-list, so an
# unexpected emergency headline is never dropped for missing a keyword.
ROUTINE_NEWS = re.compile(
    r"\b(recogniz|graduat|nominat|honou?r|award|celebrat|proclamation|recruit class|"
    r"leadership board|championship|anniversary|congratulat)",
    re.I,
)
DIGEST_NEWS = 6
POWER_FACTS = {"power_restored_pct", "customers_out", "transmission_lines"}


def _board_lines(board: dict) -> list[str]:
    """Active county facts with their values, e.g. the closed roads by name."""
    lines = []
    for key, entry in sorted(active_board(board).items()):
        if key in POWER_FACTS:
            continue  # shown in the power section
        when = short_hst(entry.get("at"))[:5]
        stamp = f" ({when})" if when else ""
        value = entry.get("value")
        if isinstance(value, list):
            lines.append(f"- {entry.get('label') or key}{stamp}:")
            lines += [f"  {v}" for v in value]
        else:
            lines.append(f"- {entry.get('label') or key}{stamp}")
    return lines


def _digest_text(board: dict, entries: list[dict], notes: list[dict]) -> str:
    lines = _board_lines(board)
    glance = next(
        (e["glance"] for e in entries if e["source"] == "GD-PIO" and e["glance"]), None
    )
    if glance:
        lines += [f"- {g}" for g in glance]
    news = [e for e in entries if not ROUTINE_NEWS.search(e["title"])][:DIGEST_NEWS]
    lines += [f"- {_when(e)} {e['title']}" for e in news]
    if notes:
        lines += [f"- Note: {n.get('subject')}" for n in notes[:2]]
    return "\n".join(lines) or "No active county notices"


def _read_mailbox() -> tuple[list[dict], list[dict]]:
    """(alerts, owner notes) from the last two weeks of mail."""
    allow = _allow_list()
    owner = _owner_from()
    alerts: list[dict] = []
    notes: list[dict] = []
    for raw in fetch_since(days=14):
        raw_from = raw.get("raw_from") or raw.get("from") or ""
        if is_owner_message(raw_from, owner):
            notes.append(parse_message(raw))
            continue
        if not sender_allowed(raw_from, allow):
            continue
        parsed = parse_message(raw)
        if parsed.get("family") != "other":
            alerts.append(parsed)
    return alerts, notes


def scrape() -> dict:
    cached = load_cache(CACHE_DIR, "county_alerts") or {}
    items: list[dict] = []
    notes: list[dict] = []
    problems: list[str] = []

    has_mail = mail_configured()
    mail_ok = False
    if has_mail:
        new_alerts: list[dict] = []
        new_notes: list[dict] = []
        try:
            new_alerts, new_notes = _read_mailbox()
            mail_ok = True
        except Exception as exc:  # noqa: BLE001 - still show the website releases
            print(f"County mailbox check failed: {exc}")
            problems.append("Email check failed; showing saved alerts.")
        items = _dedupe_merge(list(cached.get("items") or []), new_alerts)
        notes = _dedupe_merge(list(cached.get("notes") or []), new_notes)

    listing = list(cached.get("releases") or [])
    web_ok = False
    try:
        fresh = fetch_listing()
        if fresh:
            listing, web_ok = fresh, True
    except Exception as exc:  # noqa: BLE001 - still show the emails
        print(f"County press release check failed: {exc}")
    if not web_ok:
        problems.append("Kauai.gov press releases unavailable; showing saved ones.")

    board: dict = {}
    for item in sorted(items, key=lambda x: x.get("date") or ""):
        board = merge_status_board(board, item.get("facts") or [], source=item.get("subject"))

    # Match before folding, so a website copy of a folded email is folded with it
    entries, bodies = _merge_releases(
        [_email_entry(item) for item in items],
        listing,
        dict(cached.get("release_bodies") or {}),
    )
    entries = _fold_repeats(entries)[:MAX_SHOWN]

    notes_html = ""
    if notes:
        notes_html = "<h3>Community Notes</h3>" + _render_entries(
            [_email_entry(note) for note in notes]
        )

    result = {
        "id": "county_alerts",
        "label": LABEL,
        "retrieved_at": now_iso(),
        "source_urls": [LISTING_URL],
        "html": render_status_board_html(board) + _render_entries(entries) + notes_html,
        "text": _digest_text(board, entries, notes),
        "status": county_status(board, has_data=bool(entries or board)),
        "news": [{"when": _when(e), "badge": _badge(e), "title": e["title"]} for e in entries],
        "error": " ".join(problems) or None,
        "stale": not (mail_ok or web_ok),
        "layout": "full",
        "items": items,
        "notes": notes,
        "status_board": board,
        "releases": listing,
        "release_bodies": bodies,
    }
    # Committed cache for the next run. Without a mailbox it would erase saved emails.
    if has_mail:
        save_cache(CACHE_DIR, "county_alerts", result)
    return result
