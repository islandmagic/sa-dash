import datetime as dt
import html as html_module
import re
from typing import Iterable, Optional
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup


DEFAULT_HEADERS = {
    "User-Agent": "eoc-dash/1.0 (+https://github.com/)",
    "Accept-Language": "en-US,en;q=0.9",
}


def now_iso() -> str:
    hst = dt.timezone(dt.timedelta(hours=-10))
    return dt.datetime.now(tz=hst).replace(microsecond=0).isoformat()


def fetch_html(url: str, timeout: float = 10.0, headers: dict | None = None) -> str:
    request_headers = DEFAULT_HEADERS if headers is None else headers
    with httpx.Client(follow_redirects=True, timeout=timeout, headers=request_headers) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.text


def fetch_json(url: str, timeout: float = 10.0) -> dict:
    with httpx.Client(follow_redirects=True, timeout=timeout, headers=DEFAULT_HEADERS) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.json()


def clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text


_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)


def linkify(text: str, limit: int | None = None) -> str:
    """Escape text for HTML, turning bare URLs into links labelled by hostname.

    The short label keeps long URLs from stretching table columns. `limit` caps
    the visible characters without ever cutting a URL in half.
    """
    text = text or ""
    out: list[str] = []
    used = 0
    pos = 0

    def _add_text(chunk: str) -> bool:
        """Append plain text; False once the limit is reached."""
        nonlocal used
        if limit is not None and used + len(chunk) >= limit:
            out.append(html_module.escape(chunk[: limit - used]))
            return False
        out.append(html_module.escape(chunk))
        used += len(chunk)
        return True

    for match in _URL_RE.finditer(text):
        url = match.group(0).rstrip(".,;:!?")
        if url.endswith(")") and "(" not in url:
            url = url.rstrip(").,;:!?")
        try:
            host = urlsplit(url).hostname
        except ValueError:
            host = None
        if not host:
            continue
        if not _add_text(text[pos : match.start()]):
            return "".join(out)
        label = host.removeprefix("www.")
        out.append(
            f'<a href="{html_module.escape(url)}">{html_module.escape(label)}</a>'
        )
        used += len(label)
        pos = match.start() + len(url)
        if limit is not None and used >= limit:
            return "".join(out)
    _add_text(text[pos:])
    return "".join(out)


def render_feed_item(
    title: str, body_html: str, when: str = "", url: str = "", tag: str = "", note: str = ""
) -> str:
    """Expandable row: time and tag above the title, with the link inside.

    The link is kept out of the title so that tapping a row opens it.
    """
    top = []
    if when:
        top.append(f"<time>{html_module.escape(when)}</time>")
    if tag:
        top.append(f'<span class="tag">{html_module.escape(tag)}</span>')
    if note:
        top.append(f'<span class="meta">{html_module.escape(note)}</span>')
    top_html = f"{' '.join(top)}<br>" if top else ""
    link = f'<p><a href="{html_module.escape(url)}">Open on the web</a></p>' if url else ""
    return (
        f"<details><summary>{top_html}{html_module.escape(title)}</summary>"
        f"<div>{body_html}{link}</div></details>"
    )


def extract_page_summary(html: str) -> tuple[Optional[str], Optional[str]]:
    soup = BeautifulSoup(html, "lxml")
    title = clean_text(soup.title.get_text()) if soup.title else None
    heading = soup.find(["h1", "h2"])
    heading_text = clean_text(heading.get_text()) if heading else None
    meta_desc = soup.find("meta", attrs={"name": "description"})
    meta_text = clean_text(meta_desc.get("content")) if meta_desc else None
    summary = heading_text or meta_text
    return title, summary


def extract_headlines(html: str, base_url: str, limit: int = 8) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    candidates: Iterable = soup.find_all(["h1", "h2", "h3", "a"])
    results = []
    seen = set()
    for tag in candidates:
        link = tag if tag.name == "a" else tag.find("a")
        if not link or not link.get("href"):
            continue
        text = clean_text(link.get_text())
        if len(text) < 12 or len(text) > 160:
            continue
        href = link.get("href")
        url = urljoin(base_url, href)
        key = (text, url)
        if key in seen:
            continue
        seen.add(key)
        results.append({"title": text, "url": url})
        if len(results) >= limit:
            break
    return results


def scrape_status_provider(provider: dict) -> dict:
    items = []
    source_urls = []
    for source in provider.get("sources", []):
        url = source["url"]
        html = fetch_html(url)
        title, summary = extract_page_summary(html)
        items.append(
            {
                "title": source.get("label") or title or provider["label"],
                "summary": summary,
                "url": url,
            }
        )
        source_urls.append(url)
    return {
        "provider_id": provider["id"],
        "label": provider["label"],
        "type": provider["type"],
        "retrieved_at": now_iso(),
        "items": items,
        "source_urls": source_urls,
        "error": None,
        "stale": False,
    }


def scrape_news_provider(provider: dict) -> dict:
    sources_out = []
    limit = provider.get("limit", 8)
    source_urls = []
    for source in provider.get("sources", []):
        url = source["url"]
        html = fetch_html(url)
        headlines = extract_headlines(html, url, limit=limit)
        sources_out.append(
            {
                "source": source.get("label") or url,
                "url": url,
                "headlines": headlines,
            }
        )
        source_urls.append(url)
    return {
        "provider_id": provider["id"],
        "label": provider["label"],
        "type": provider["type"],
        "retrieved_at": now_iso(),
        "items": sources_out,
        "source_urls": source_urls,
        "error": None,
        "stale": False,
    }


def short_hst(value: str | None) -> str:
    """'MM-DD HH:MM' in HST from an ISO timestamp, or '' when unparseable."""
    if not value:
        return ""
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        m = re.match(r"\d{4}-(\d{2}-\d{2})[ T](\d{2}:\d{2})", str(value))
        return f"{m[1]} {m[2]}" if m else ""
    hst = dt.timezone(dt.timedelta(hours=-10))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(hst)
    return parsed.strftime("%m-%d %H:%M")


_ABBREVIATIONS = {
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "st", "rd", "ave", "hwy", "rte", "no", "mt", "dr", "mr", "ms", "approx", "vs",
}


def first_sentence(text: str, limit: int = 140) -> str:
    """First sentence, without URLs (dead weight over radio), cut at a word."""
    text = re.sub(r"\s*(?:Details:\s*)?https?://\S+", "", text or "")
    text = clean_text(text)
    for m in re.finditer(r"(\w+)[.!?]\)?\s+(?=[A-Z0-9])", text):
        if m[1].lower() not in _ABBREVIATIONS and not m[1].isupper():
            text = text[: m.end()].rstrip()
            break
    if len(text) > limit:
        text = text[: limit - 3].rsplit(" ", 1)[0] + "..."
    return text
