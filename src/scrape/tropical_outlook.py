"""CPHC / NHC EPAC tropical cyclone outlook."""

from __future__ import annotations

import html as html_module
import re

from src.scrape.base import now_iso
from src.scrape.rss import parse_rss, scrape_rss
from src.scrape.status import tropical_status

CPHC_URL = "https://www.nhc.noaa.gov/index-cp.xml"
EPAC_URL = "https://www.nhc.noaa.gov/index-ep.xml"


def _first_paragraph(summary: str) -> str:
    text = re.sub(r"<[^>]+>", " ", summary or "")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    # Split on double spaces / period+space for a short lead
    parts = re.split(r"(?<=\.)\s+", text)
    return parts[0] if parts else text[:400]


# West of this longitude an Eastern Pacific storm is worth a line in the digest.
EPAC_WATCH_LON = -130.0

_POSITION_RE = re.compile(
    r"located near (-?[\d.]+),\s*(-?[\d.]+) with movement (\w+) at (\d+) mph", re.I
)
_WINDS_RE = re.compile(r"maximum sustained winds of about (\d+) mph", re.I)
_FORMATION_RE = re.compile(
    r"\*?\s*Formation chance through (48 hours|7 days)\.+\s*(\w+)\.+\s*(\d+) percent\.?",
    re.I,
)


def _storm_line(cyclone: dict) -> tuple[str, float | None]:
    """('Hurricane X: 19.3N 108.3W, SW 3 mph, winds 75 mph', longitude)."""
    name = re.sub(r"^Summary for\s+", "", cyclone.get("title") or "Cyclone")
    name = re.sub(r"\s*\(.*?\)\s*$", "", name)
    summary = re.sub(r"<[^>]+>", " ", cyclone.get("summary") or "")
    pos = _POSITION_RE.search(summary)
    winds = _WINDS_RE.search(summary)
    bits, lon = [], None
    if pos:
        lat, lon = float(pos[1]), float(pos[2])
        bits.append(f"{abs(lat):.1f}{'N' if lat >= 0 else 'S'} {abs(lon):.1f}{'W' if lon < 0 else 'E'}")
        bits.append(f"{pos[3]} {pos[4]} mph")
    if winds:
        bits.append(f"winds {winds[1]} mph")
    return name + (": " + ", ".join(bits) if bits else ""), lon


def outlook_digest(summary: str, limit: int = 400) -> str:
    """Outlook body without the product header, active-systems recap or signature."""
    text = re.sub(r"<br\s*/?>", "\n", summary or "", flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    m = re.search(r"For the [^:\n]*:", text)
    if m:
        text = text[m.end():]
    text = text.split("$$")[0]
    paragraphs = [
        re.sub(r"\s+", " ", para).strip() for para in re.split(r"\n\s*\n", text)
    ]
    keep = [p for p in paragraphs if p and not p.lower().startswith("active systems")]
    out = " ".join(keep)
    out = _FORMATION_RE.sub(lambda f: f"{'48h' if f[1].startswith('48') else '7d'} {f[2].lower()} {f[3]}%.", out)
    out = re.sub(r"\s+", " ", out).strip()
    if len(out) > limit:
        out = out[: limit - 3].rsplit(" ", 1)[0] + "..."
    return out


def _digest_lines(label: str, cyclones: list[dict], outlook: dict | None) -> list[str]:
    short = "CPHC" if "CPHC" in label else "EPAC"
    lines: list[str] = []
    if short == "CPHC":
        if cyclones:
            lines += [f"CPHC: {_storm_line(c)[0]}" for c in cyclones]
        else:
            lines.append("CPHC: No tropical cyclones")
        body = outlook_digest((outlook or {}).get("summary") or "")
        if body:
            lines.append(f"Outlook: {body}")
        return lines
    near, far = [], []
    for cyclone in cyclones:
        line, lon = _storm_line(cyclone)
        (near if lon is not None and lon <= EPAC_WATCH_LON else far).append(line)
    lines += [f"EPAC: {line}" for line in near]
    if far:
        more = "more " if near else ""
        lines.append(f"EPAC: {len(far)} {more}active east of 130W")
    if not cyclones:
        lines.append("EPAC: No tropical cyclones")
    return lines


def _basin_block(label: str, items: list[dict]) -> tuple[str, bool, list[str]]:
    """Return (html, has_active_cyclone, text_lines)."""
    cyclones = [i for i in items if (i.get("title") or "").lower().startswith("summary for")]
    outlook = next(
        (i for i in items if "tropical weather outlook" in (i.get("title") or "").lower()),
        None,
    )
    active = bool(cyclones)
    parts: list[str] = [f"<h3>{html_module.escape(label)}</h3>"]
    text_lines = _digest_lines(label, cyclones, outlook)

    if cyclones:
        for c in cyclones:
            title = html_module.escape(c.get("title") or "Cyclone")
            url = html_module.escape(c.get("url") or "")
            summary = html_module.escape(_first_paragraph(c.get("summary") or ""))
            link = f'<a href="{url}">{title}</a>' if url else title
            parts.append(f"<p><strong>{link}</strong><br/>{summary}</p>")
    else:
        quiet = "No tropical cyclones at this time."
        if outlook and "no tropical cyclones" in (outlook.get("summary") or "").lower():
            quiet = _first_paragraph(outlook.get("summary") or "") or quiet
        parts.append(f"<p>{html_module.escape(quiet)}</p>")

    if outlook and active:
        lead = _first_paragraph(outlook.get("summary") or "")
        if lead:
            parts.append(f"<p class=\"info\">{html_module.escape(lead)}</p>")
    elif outlook and not active:
        lead = _first_paragraph(outlook.get("summary") or "")
        if lead and "no tropical cyclones" not in lead.lower():
            parts.append(f"<p class=\"info\">{html_module.escape(lead)}</p>")

    return "".join(parts), active, text_lines


def scrape() -> dict:
    cp_items = scrape_rss(CPHC_URL, limit=15)
    ep_items = scrape_rss(EPAC_URL, limit=15)

    cp_html, cp_active, cp_text = _basin_block("Central Pacific (CPHC)", cp_items)
    ep_html, ep_active, ep_text = _basin_block("Eastern Pacific (NHC)", ep_items)

    links_html = (
        '<p class="info">'
        '<a href="https://kiloino.org/kilauea">Kilo ʻino</a>'
        " · "
        '<a href="https://www.nhc.noaa.gov">NHC</a>'
        " · "
        '<a href="https://www.youtube.com/@WorldWideWeatherWatch/videos">World Wide Weather Watch</a>'
        "</p>"
    )
    body = links_html + cp_html + ep_html
    text = "\n".join(cp_text + ep_text)

    return {
        "id": "tropical_outlook",
        "label": 'Tropical (<a href="https://www.nhc.noaa.gov">CPHC / NHC</a>)',
        "retrieved_at": now_iso(),
        "source_urls": [CPHC_URL, EPAC_URL],
        "html": body,
        "text": text,
        "error": None,
        "stale": False,
        "status": tropical_status(cp_active, ep_active, has_data=bool(cp_items and ep_items)),
        "signals": {"cp_active": cp_active, "ep_active": ep_active},
    }
