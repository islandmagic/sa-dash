import datetime as dt
import html as html_module
import re
from pathlib import Path

from bs4 import BeautifulSoup

HST = dt.timezone(dt.timedelta(hours=-10))


def _format_ts(ts: str | None) -> str:
    if not ts:
        return "unknown"
    try:
        parsed = dt.datetime.fromisoformat(ts)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=HST)
        return parsed.astimezone(HST).strftime("%Y-%m-%d %H:%M HST")
    except ValueError:
        return ts


def _load_cron_schedule() -> tuple[int, tuple[int, ...]] | None:
    workflow_path = (
        Path(__file__).resolve().parents[2] / ".github" / "workflows" / "generate.yml"
    )
    try:
        contents = workflow_path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'^\s*-\s*cron:\s*"([^"]+)"', contents, flags=re.MULTILINE)
    if not match:
        return None
    cron = match.group(1).strip()
    parts = cron.split()
    if len(parts) < 2:
        return None
    minute_str, hour_str = parts[0], parts[1]
    if not minute_str.isdigit():
        return None
    minute = int(minute_str)
    hours: list[int] = []
    for token in hour_str.split(","):
        token = token.strip()
        if not token:
            continue
        if token == "*":
            hours.extend(range(24))
            continue
        if "-" in token:
            start_str, end_str = token.split("-", 1)
            if not (start_str.isdigit() and end_str.isdigit()):
                return None
            start = int(start_str)
            end = int(end_str)
            if start > end:
                return None
            hours.extend(range(start, end + 1))
            continue
        if not token.isdigit():
            return None
        hours.append(int(token))
    if not hours:
        return None
    return minute, tuple(sorted(set(hours)))


def _next_update_ts(
    generated_at: str | None, schedule: tuple[int, tuple[int, ...]] | None
) -> str:
    if not generated_at:
        return "unknown"
    if not schedule:
        return "unknown"
    try:
        parsed = dt.datetime.fromisoformat(generated_at)
    except ValueError:
        return "unknown"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=HST)
    now_utc = parsed.astimezone(dt.timezone.utc)
    minute, hours = schedule
    base_date = now_utc.date()
    for day_offset in (0, 1):
        day = base_date + dt.timedelta(days=day_offset)
        for hour in hours:
            candidate = dt.datetime(
                day.year,
                day.month,
                day.day,
                hour,
                minute,
                tzinfo=dt.timezone.utc,
            )
            if candidate > now_utc:
                return candidate.astimezone(HST).strftime("%H:%M HST")
    next_day = base_date + dt.timedelta(days=1)
    fallback = dt.datetime(
        next_day.year,
        next_day.month,
        next_day.day,
        hours[0],
        minute,
        tzinfo=dt.timezone.utc,
    )
    return fallback.astimezone(HST).strftime("%H:%M HST")


def _label_to_id(label: str) -> str:
    text = re.sub(r"<[^>]+>", "", label)
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text or "section"


def _ensure_compact_tables(fragment: str) -> str:
    """Wrap every table in a horizontal-scroll container and mark compact styling."""
    if "<table" not in fragment.lower():
        return fragment
    soup = BeautifulSoup(f"<body>{fragment}</body>", "lxml")
    body = soup.body
    if not body:
        return fragment
    for table in list(body.find_all("table", recursive=True)):
        parent = table.parent
        if parent and parent.name == "div":
            pclass = parent.get("class") or []
            if isinstance(pclass, str):
                pclass = pclass.split()
            if "status-table-wrap" in pclass:
                tclass = table.get("class") or []
                if isinstance(tclass, str):
                    tclass = tclass.split()
                if "status-table-compact" not in tclass:
                    tclass.append("status-table-compact")
                    table["class"] = tclass
                continue
        tclass = table.get("class") or []
        if isinstance(tclass, str):
            tclass = tclass.split()
        if "status-table-compact" not in tclass:
            tclass.append("status-table-compact")
            table["class"] = tclass
        wrap = soup.new_tag("div", attrs={"class": "status-table-wrap"})
        table.wrap(wrap)
    return body.decode_contents()


def _stylesheet() -> str:
    """style.css with comments and spare whitespace removed."""
    css = (Path(__file__).parent / "style.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"\s+", " ", css)
    return re.sub(r"\s*([{};,>])\s*|:\s+", lambda m: m.group(1) or ":", css).strip()


def _provider_label(provider: dict) -> str:
    """Display label. A module that never loaded only has its id, e.g. att_mobile."""
    label = str(provider.get("label") or "")
    if label == provider.get("id"):
        return label.replace("_", " ").capitalize()
    return label


def _split_label(label: str) -> tuple[str, str]:
    """('Power', '<a href=...>KIUC</a>') from 'Power (<a href=...>KIUC</a>)'."""
    match = re.match(r"^(.*?)\s*\((.*)\)\s*$", label, flags=re.S)
    if match and match.group(1):
        return match.group(1), match.group(2)
    return label, ""


def _short_time(ts: str | None, generated_at: str | None) -> str:
    """'06:08' on the day the page was generated, '12-16 22:00' otherwise."""
    full = _format_ts(ts)
    match = re.match(r"^\d{4}-(\d{2}-\d{2}) (\d{2}:\d{2}) HST$", full)
    if not match:
        return full
    if full[:10] == _format_ts(generated_at)[:10]:
        return match.group(2)
    return f"{match.group(1)} {match.group(2)}"


def _module_status(provider: dict) -> tuple[str, str]:
    """(level, summary) to display. Old or missing data never counts as ok."""
    status = provider.get("status") or {}
    level = status.get("level") or "unknown"
    summary = str(status.get("summary") or "No data")
    if provider.get("stale"):
        summary = f"{summary} (stale)" if status else "No data"
        if level not in {"warn", "alert"}:
            level = "unknown"
    return level, summary


def _render_tile(provider: dict) -> str:
    level, summary = _module_status(provider)
    title, _ = _split_label(_provider_label(provider))
    anchor = html_module.escape(str(provider.get("id") or ""))
    return (
        f'<a class="lv-{level}" href="#{anchor}"><b>{title}</b>'
        f"<span>{html_module.escape(summary)}</span></a>"
    )


def _shorten_times(body: str, generated_at: str) -> str:
    """Trim 'YYYY-MM-DD HH:MM HST' stamps; the page header carries date and zone."""
    today = _format_ts(generated_at)[:10]
    return re.sub(
        r"\b(\d{4})-(\d{2}-\d{2}) (\d{2}:\d{2}) HST\b",
        lambda m: m[3] if f"{m[1]}-{m[2]}" == today else f"{m[2]} {m[3]}",
        body,
    )


def _render_module(provider: dict, generated_at: str, collapsed: bool) -> str:
    title, source = _split_label(_provider_label(provider))
    classes = ["module"]
    if provider.get("stale"):
        classes.append("module--stale")
    if provider.get("layout") == "full" or provider.get("full_width") or collapsed:
        classes.append("module--full")
    level, summary = _module_status(provider)
    if level in {"warn", "alert"}:
        classes.append(f"lv-{level}")

    retrieved = provider.get("retrieved_at")
    stamp = (
        f'<time datetime="{html_module.escape(str(retrieved or ""))}">'
        f"{html_module.escape(_short_time(retrieved, generated_at))}</time>"
    )
    meta = f'<p class="meta">{source} · {stamp}</p>' if source else f'<p class="meta">{stamp}</p>'
    badge = (
        ' <span class="status-badge status-badge--stale">Stale</span>'
        if provider.get("stale")
        else ""
    )
    error = provider.get("error")
    note = (
        f'<p class="provider-status status--error">{html_module.escape(str(error))}</p>'
        if error
        else ""
    )
    body = _ensure_compact_tables(provider.get("html") or "<p>No updates available.</p>")
    # Module titles are h3 on this page, so headings inside a module go one lower
    body = re.sub(r"<(/?)h3\b", r"<\1h4", body)
    body = _shorten_times(body, generated_at)

    if collapsed:
        sum_html = html_module.escape(summary) if provider.get("status") else ""
        content = (
            f'<details><summary class="head"><h3>{title}{badge}</h3>'
            f'<span class="sum">{sum_html}</span></summary>{meta}{note}{body}</details>'
        )
    else:
        content = f'<div class="head"><h3>{title}{badge}</h3>{meta}</div>{note}{body}'
    anchor = html_module.escape(str(provider.get("id") or _label_to_id(title)))
    return f'<section class="{" ".join(classes)}" id="{anchor}">{content}</section>'


def _group_providers(providers: list[dict], sections: list[dict] | None) -> list[dict]:
    """Providers arranged by page section; anything not listed lands in 'Other'."""
    if not sections:
        return [{"title": "", "providers": providers, "collapsed": []}]
    by_id = {p.get("id"): p for p in providers}
    groups = []
    placed = set()
    for section in sections:
        members = [by_id[m] for m in section["modules"] if m in by_id]
        placed.update(m.get("id") for m in members)
        if members:
            groups.append({**section, "providers": members})
    rest = [p for p in providers if p.get("id") not in placed]
    if rest:
        groups.append({"title": "Other", "providers": rest})
    return groups


def render_html(
    island_name: str,
    providers: list[dict],
    generated_at: str,
    event: dict | None = None,
    sections: list[dict] | None = None,
) -> str:
    banner_html = ""
    event_banner = ""
    if event and event.get("active"):
        reasons = html_module.escape(", ".join(event.get("reasons") or []) or "active")
        event_banner = (
            '<div class="banner" role="status">'
            f"<strong>Event Mode</strong> {reasons}</div>"
        )
    modules = []
    for provider in providers:
        if provider.get("skip"):
            continue
        if provider.get("banner") or provider.get("id") == "breaking_news":
            banner_html = (
                '<div class="banner" role="alert"><strong>Breaking News</strong>'
                f'{provider.get("html") or ""}</div>'
            )
            continue
        modules.append(provider)

    tiles = []
    nav_links = []
    content = []
    for group in _group_providers(modules, sections):
        title = group["title"]
        if title:
            group_id = _label_to_id(title)
            content.append(f'<h2 id="{group_id}">{html_module.escape(title)}</h2>')
            if group.get("strip"):
                tiles += [_render_tile(p) for p in group["providers"]]
            else:
                nav_title = html_module.escape(group.get("nav") or title)
                nav_links.append(f'<a href="#{group_id}">{nav_title}</a>')
        collapsed = group.get("collapsed") or []
        content.append('<div class="modules">')
        content += [
            _render_module(p, generated_at, p.get("id") in collapsed)
            for p in group["providers"]
        ]
        content.append("</div>")
    if sections:
        nav_links.append('<a href="digest.txt">Text version</a>')
    nav = f'<nav class="jump">{"".join(nav_links)}</nav>' if nav_links else ""
    if tiles:
        nav = f'<nav class="strip" aria-label="Status">{"".join(tiles)}</nav>{nav}'

    generated = _format_ts(generated_at)
    next_update = _next_update_ts(generated_at, _load_cron_schedule())
    next_html = "" if next_update == "unknown" else f" · next ~{next_update.removesuffix(' HST')}"
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{island_name} Dashboard</title>
  <link rel="icon" href="data:,">
  <style>{_stylesheet()}</style>
</head>
<body>
  <header>
    <h1>{island_name} Dashboard</h1>
    <p class="meta">{generated}{next_html}</p>
  </header>
  {banner_html}{event_banner}{nav}
  <main>{"".join(content)}</main>
  <footer>
    <p>This page aggregates publicly available data from multiple sources. Information may be delayed, incomplete, or contain errors. Always refer to official sources for confirmation.</p>
    <p>By email: write to <code>query@saildocs.com</code> with <code>send http://kauai.islandmagic.co</code> in the body, or <code>send http://kauai.islandmagic.co/digest.txt</code> for the short text version.</p>
    <p><a href="https://github.com/islandmagic/sa-dash/issues">Report an issue</a></p>
  </footer>
</body>
</html>
"""
    return html
