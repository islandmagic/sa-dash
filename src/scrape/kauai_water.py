import datetime as dt
import html
import re
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

from src.scrape.base import clean_text, fetch_html, first_sentence, now_iso, render_feed_item
from src.scrape.status import HST, water_status


WATER_URL = "https://www.kauaiwater.org/service-outages/"


def _extract_reported_outages(page_html: str, limit: int = 5) -> list[dict]:
    soup = BeautifulSoup(page_html, "lxml")
    heading = soup.find(
        lambda tag: tag.name in {"h2", "h3"}
        and clean_text(tag.get_text()) == "Reported Outages"
    )
    if not heading:
        return []

    container = heading.find_parent("div") or heading.parent
    outages_list = None
    if container:
        outages_list = container.find("ul", class_="wp-block-latest-posts__list")

    if outages_list is None:
        outages_list = soup.find("ul", class_="lp-service-outages")

    if outages_list is None:
        return []

    items = []
    for li in outages_list.find_all("li", recursive=False):
        title_link = li.find("a", class_="wp-block-latest-posts__post-title")
        title = clean_text(title_link.get_text()) if title_link else None
        url = title_link.get("href") if title_link else WATER_URL
        excerpt = li.find("div", class_="wp-block-latest-posts__post-excerpt")
        summary = clean_text(excerpt.get_text()) if excerpt else None
        published = li.find("time", class_="wp-block-latest-posts__post-date")
        published_date = None
        if published:
            raw_datetime = published.get("datetime")
            if raw_datetime:
                try:
                    parsed = datetime.fromisoformat(raw_datetime)
                    hst = parsed.astimezone(timezone(timedelta(hours=-10)))
                    published_date = hst.strftime("%Y-%m-%d %H:%M HST")
                except ValueError:
                    published_date = clean_text(published.get_text())
            else:
                published_date = clean_text(published.get_text())
        if title:
            items.append(
                {
                    "title": title,
                    "url": url,
                    "summary": summary,
                    "published_date": published_date,
                }
            )
        if len(items) >= limit:
            break
    return items


_NOTICE_PREFIXES = (
    r"\d{1,2}:\d{2}\s*[ap]\.?\s*m\.?",  # 12:30 p.m.
    r"\(?(?:FINAL )?UPDATE\)?",
    r"\d{2}-\d{2}-\d{4}",  # 10-05-2026
    r"[A-Z'\u02bb ]{3,}(?=\s+-)",  # KEKAHA
    r"-",
)


def _strip_notice_prefix(summary: str) -> str:
    """'12:30 p.m. 10-05-2026 KEKAHA - Emergency ...' -> 'Emergency ...'."""
    text = clean_text(summary)
    changed = True
    while changed:
        changed = False
        for pattern in _NOTICE_PREFIXES:
            new = re.sub(rf"^{pattern}\s*", "", text)
            if new != text:
                text, changed = new, True
    return text


def _digest_text(items: list[dict], now: dt.datetime | None = None) -> str:
    """Notices from the last 72 hours that do not report water restored."""
    now = (now or dt.datetime.now(tz=HST)).astimezone(HST)
    oldest = (now - dt.timedelta(hours=72)).strftime("%Y-%m-%d %H:%M")
    lines = []
    for item in items:
        summary = item.get("summary") or ""
        when = item.get("published_date") or ""
        if "restored" in summary.lower() or (when or "9999")[:16] < oldest:
            continue
        body = _strip_notice_prefix(summary)
        lines.append(f"- {item['title']} ({when[5:16]}): {first_sentence(body)}")
    return "\n".join(lines) or "No active water notices"


def scrape() -> dict:
    page_html = fetch_html(WATER_URL)
    items = _extract_reported_outages(page_html, limit=5)
    if items:
        block_html = "".join(
            render_feed_item(
                item["title"],
                html.escape(item.get("summary") or "No details available."),
                when=item.get("published_date") or "",
                url=item.get("url") or "",
            )
            for item in items
        )
        text = _digest_text(items)
    else:
        block_html = "<p>No reported outages found.</p>"
        text = "No reported outages found."

    return {
        "id": "kauai_water",
        "label": f"Water (<a href=\"{WATER_URL}\">Dept. of Water</a>)",
        "retrieved_at": now_iso(),
        "source_urls": [WATER_URL],
        "html": block_html,
        "text": text,
        "error": None,
        "stale": False,
        "status": water_status(items),
    }
