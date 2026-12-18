"""Plain-text digest renderer for low-bandwidth / Winlink delivery."""

from __future__ import annotations

import html
import re
import unicodedata

from bs4 import BeautifulSoup

from src.scrape.base import short_hst
from src.scrape.status import active_board, display_status

# (provider id, name in the status block, detail section). Order sets the
# order within the status block's level groups and within each section.
DIGEST_MODULES = (
    ("weather_kauai", "Weather", "THREATS"),
    ("tropical_outlook", "Tropical", "THREATS"),
    ("kiuc", "Power", "POWER"),
    ("hidot_status", "Roads", "ROADS"),
    ("kauai_water", "Water", "WATER"),
    ("county_alerts", "County", "COUNTY"),
    ("verizon_mobile", "Verizon", "MOBILE"),
    ("att_mobile", "AT&T", "MOBILE"),
    ("kauai_solid_waste", "Waste", "WASTE/DEBRIS"),
    ("kauai_recovers", "Debris", "WASTE/DEBRIS"),
)
# Detail sections, most important first. Over budget, the last ones go first.
SECTION_ORDER = ("THREATS", "POWER", "ROADS", "WATER", "COUNTY", "MOBILE", "WASTE/DEBRIS")
# Printed even when the module is ok: threats, and county news worth reading anyway.
ALWAYS_SHOWN = {"THREATS", "COUNTY"}
# Never dropped to meet the size budget.
NEVER_TRIMMED = {"THREATS"}

LEVEL_MARK = {"alert": "!!", "warn": "! ", "unknown": "? "}
LEVEL_RANK = {"alert": 0, "warn": 1, "unknown": 2, "info": 3, "ok": 3}

SECTION_CHAR_CAP = 500
# Modules that need more room than the default cap.
MODULE_CHAR_CAPS = {"county_alerts": 1000}
EVENT_TARGET = 3000
DIGEST_CHAR_CAP = 12_000


_HAWAIIAN_MAP = str.maketrans(
    {
        "ʻ": "'",
        "ʼ": "'",
        "‘": "'",
        "’": "'",
        "ā": "a",
        "Ā": "A",
        "ē": "e",
        "Ē": "E",
        "ī": "i",
        "Ī": "I",
        "ō": "o",
        "Ō": "O",
        "ū": "u",
        "Ū": "U",
        "—": "-",
        "–": "-",
        "…": "...",
    }
)


def ascii_fold(text: str) -> str:
    """Strip Hawaiian diacritics and non-ASCII for radio-friendliness."""
    if not text:
        return ""
    text = text.translate(_HAWAIIAN_MAP)
    normalized = unicodedata.normalize("NFKD", text)
    folded = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return folded.encode("ascii", "replace").decode("ascii")


def html_to_text(fragment: str) -> str:
    """Convert an HTML fragment to compact plain text."""
    if not fragment:
        return ""
    soup = BeautifulSoup(f"<body>{fragment}</body>", "lxml")
    body = soup.body
    if not body:
        return ""

    for tag in body.find_all(["script", "style"]):
        tag.decompose()

    lines: list[str] = []

    def _emit(text: str) -> None:
        text = re.sub(r"[ \t]+", " ", text).strip()
        if text:
            lines.append(text)

    for el in body.descendants:
        if getattr(el, "name", None) is None:
            continue
        name = el.name
        if name in {"h1", "h2", "h3", "h4"}:
            _emit(el.get_text(" ", strip=True).upper())
        elif name == "p":
            _emit(el.get_text(" ", strip=True))
        elif name == "li":
            _emit(f"- {el.get_text(' ', strip=True)}")
        elif name == "tr":
            cells = [
                c.get_text(" ", strip=True)
                for c in el.find_all(["th", "td"], recursive=False)
            ]
            if cells:
                _emit(" | ".join(cells))
        elif name == "details":
            summary = el.find("summary")
            title = summary.get_text(" ", strip=True) if summary else "Details"
            # Body without the summary
            clone_parts = []
            for child in el.children:
                if getattr(child, "name", None) == "summary":
                    continue
                if hasattr(child, "get_text"):
                    clone_parts.append(child.get_text(" ", strip=True))
                elif isinstance(child, str):
                    clone_parts.append(child.strip())
            body_txt = " ".join(p for p in clone_parts if p)
            if body_txt:
                _emit(f"{title}: {body_txt}")
            else:
                _emit(title)
        elif name == "br":
            lines.append("")

    # Fallback if nothing structured was emitted
    if not lines:
        _emit(body.get_text(" ", strip=True))

    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def _cap(text: str, limit: int) -> str:
    """Cut at a line boundary when possible, so no line ends mid-word."""
    if len(text) <= limit:
        return text
    kept: list[str] = []
    used = 0
    for line in text.splitlines():
        if used + len(line) + 1 > limit - 4:
            break
        kept.append(line)
        used += len(line) + 1
    if not kept:
        return text[: limit - 3].rsplit(" ", 1)[0] + "..."
    return "\n".join(kept) + "\n..."


def _provider_text(provider: dict) -> str:
    if provider.get("text"):
        return str(provider["text"]).strip()
    return html_to_text(provider.get("html") or "")


def _mobile_summary(body: str) -> str:
    """Collapse carrier tables into one useful line.

    Prefer an existing scraper `text` summary. When falling back from HTML
    tables, skip the header row and join Town: Status pairs.
    """
    lines = [ln.strip() for ln in (body or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    # Already a compact summary from the scraper
    if len(lines) == 1 and " | " not in lines[0]:
        return lines[0]
    if lines[0].lower().startswith(("verizon:", "at&t:", "att:")):
        return lines[0]

    rows = lines
    if rows and rows[0].lower().startswith("town |"):
        rows = rows[1:]
    pairs: list[str] = []
    for row in rows:
        cells = [c.strip() for c in row.split("|")]
        if len(cells) >= 2 and cells[0] and cells[1]:
            pairs.append(f"{cells[0]}: {cells[1]}")
    return "; ".join(pairs) if pairs else (lines[0] if lines else "")


def _status(provider: dict) -> tuple[str, str]:
    """(level, summary) for the digest; stale data says how old it is."""
    level, summary = display_status(provider)
    if provider.get("stale"):
        summary = summary.removesuffix(" (stale)")
        when = short_hst(provider.get("retrieved_at"))
        summary += f", as of {when}" if when else ", age unknown"
    return level, summary


def digest_state(providers: list[dict], sent_at: str) -> dict:
    """What a sent digest said, so the next one can mark changes."""
    by_id = {p.get("id"): p for p in providers if p.get("id")}
    statuses = {
        pid: list(display_status(by_id[pid]))
        for pid, _, _ in DIGEST_MODULES
        if pid in by_id and not by_id[pid].get("skip")
    }
    weather = by_id.get("weather_kauai") or {}
    return {
        "sent_at": sent_at,
        "statuses": statuses,
        "alert_events": list((weather.get("signals") or {}).get("alert_events") or []),
    }


def _power_extras(by_id: dict) -> list[str]:
    """County alert facts about power: % restored, customers out, lines up."""
    board = (by_id.get("county_alerts") or {}).get("status_board") or {}
    facts = active_board(board)
    lines = []
    for key in ("power_restored_pct", "customers_out", "transmission_lines"):
        entry = facts.get(key)
        if entry:
            when = short_hst(entry.get("at"))
            lines.append(f"County: {entry.get('label')}" + (f" ({when})" if when else ""))
    return lines


def _module_body(pid: str, provider: dict) -> str:
    body = _provider_text(provider)
    if pid in {"verizon_mobile", "att_mobile"}:
        body = _mobile_summary(body)
    return _cap(body, MODULE_CHAR_CAPS.get(pid, SECTION_CHAR_CAP)) if body else ""


def _status_block(
    modules: list[tuple[str, str, dict]],
    previous: dict | None,
    alert_events: list[str],
) -> list[str]:
    prev = (previous or {}).get("statuses") or {}
    lines: list[str] = []
    if previous and previous.get("sent_at"):
        lines.append(f"STATUS (* = changed since {short_hst(previous['sent_at'])})")
    else:
        lines.append("STATUS")
    ok: list[str] = []
    ranked = sorted(
        enumerate(modules), key=lambda im: (LEVEL_RANK.get(_status(im[1][2])[0], 2), im[0])
    )
    for _, (pid, name, provider) in ranked:
        level, summary = _status(provider)
        changed = bool(previous) and prev.get(pid) != list(display_status(provider))
        star = " *" if changed else ""
        if level in LEVEL_MARK:
            lines.append(f"{LEVEL_MARK[level]} {name}: {summary}{star}")
        else:
            ok.append(f"{name}{star}")
    if ok:
        lines.append("ok " + ", ".join(ok))

    cleared: list[str] = []
    if previous:
        now_levels = {pid: display_status(p)[0] for pid, _, p in modules}
        names = {pid: name for pid, name, _ in DIGEST_MODULES}
        for pid, (level, _summary) in prev.items():
            if level in {"warn", "alert"} and now_levels.get(pid) in {"ok", "info"}:
                cleared.append(names.get(pid, pid))
        cleared += [e for e in previous.get("alert_events") or [] if e not in alert_events]
    if cleared:
        lines.append("CLEARED: " + ", ".join(cleared))
    return lines


def render_digest(
    island_name: str,
    providers: list[dict],
    generated_at: str,
    event: dict | None = None,
    previous: dict | None = None,
    full: bool = False,
) -> str:
    """Plain-text situational digest for radio email: status first, then only what is wrong.

    `previous` is `digest_state` from the last digest sent, for change marks.
    `full` prints every module's details, for single-module previews.
    """
    by_id = {p.get("id"): p for p in providers if p.get("id")}
    event = event or {}

    stamp = short_hst(generated_at) or "time unknown"
    header = f"{island_name.upper()} {stamp} HST"
    if event.get("active"):
        header += " | EVENT: " + ("; ".join(event.get("reasons") or []) or "active")
    parts: list[str] = [header]

    breaking = by_id.get("breaking_news") or {}
    if not breaking.get("skip") and (breaking.get("html") or "").strip():
        parts += ["", "== BREAKING ==", _cap(html_to_text(breaking["html"]), SECTION_CHAR_CAP)]

    modules = [
        (pid, name, by_id[pid])
        for pid, name, _ in DIGEST_MODULES
        if pid in by_id and not by_id[pid].get("skip")
    ]
    alert_events = list(
        ((by_id.get("weather_kauai") or {}).get("signals") or {}).get("alert_events") or []
    )
    if modules:
        parts += [""] + _status_block(modules, previous, alert_events)

    sections: list[tuple[str, list[str]]] = []
    section_of = {pid: section for pid, _, section in DIGEST_MODULES}
    for section in SECTION_ORDER:
        bodies: list[str] = []
        for pid, _name, provider in modules:
            if section_of[pid] != section:
                continue
            level = display_status(provider)[0]
            if full or section in ALWAYS_SHOWN or level not in {"ok", "info"}:
                body = _module_body(pid, provider)
                if body:
                    bodies.append(body)
        if section == "POWER" and (bodies or full):
            bodies += _power_extras(by_id)
        if bodies:
            sections.append((section, bodies))

    def assemble(kept: list[tuple[str, list[str]]], dropped: list[str]) -> str:
        out = list(parts)
        for section, bodies in kept:
            out += ["", f"== {section} =="] + bodies
        if dropped:
            out += ["", "(trimmed for size: " + ", ".join(s.lower() for s in dropped) + ")"]
        return "\n".join(out).strip() + "\n"

    dropped: list[str] = []
    digest = assemble(sections, dropped)
    while len(digest) > EVENT_TARGET:
        trimmable = [i for i, (name, _) in enumerate(sections) if name not in NEVER_TRIMMED]
        if not trimmable:
            break
        dropped.insert(0, sections.pop(trimmable[-1])[0])
        digest = assemble(sections, dropped)

    digest = ascii_fold(digest)
    if len(digest) > DIGEST_CHAR_CAP:
        digest = digest[: DIGEST_CHAR_CAP - 20].rstrip() + "\n...(truncated)\n"
    return digest
