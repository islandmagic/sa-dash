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
    title, _ = _split_label(str(provider.get("label", "")))
    anchor = html_module.escape(str(provider.get("id") or ""))
    return (
        f'<a class="lv-{level}" href="#{anchor}"><b>{title}</b>'
        f"<span>{html_module.escape(summary)}</span></a>"
    )


def _render_module(provider: dict, generated_at: str, collapsed: bool) -> str:
    title, source = _split_label(str(provider.get("label", "")))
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
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #fff;
      --text: #111;
      --text-muted: #555;
      --border: #e2e2e2;
      --header-border: #ddd;
      --module-bg: #fff;
      --link: #0b4d9b;
      --code-bg: #f5f5f5;
      --footer-border: #eee;
      --status-text: #111;
      --stale-bg: #fffbe6;
      --stale-border: #e6b800;
      --stale-badge-bg: #fff4cc;
      --stale-badge-text: #7a5d00;
      --error-text: #8a1c1c;
      --breaking-bg: #fde2e2;
      --breaking-border: #c62828;
      --breaking-label: #b71c1c;
      --warn-text: #8a6d00;
      --alert-text: #8a1c1c;
      --shadow: rgba(0, 0, 0, 0.05);
      --row-hover: rgba(0, 0, 0, 0.03);
      --table-row-border: rgba(0, 0, 0, 0.08);
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #121212;
        --text: #e8e8e8;
        --text-muted: #aaa;
        --border: #333;
        --header-border: #333;
        --module-bg: #1a1a1a;
        --link: #6eb3ff;
        --code-bg: #2a2a2a;
        --footer-border: #333;
        --status-text: #e8e8e8;
        --stale-bg: #2a2610;
        --stale-border: #b89400;
        --stale-badge-bg: #3d3510;
        --stale-badge-text: #e6c84a;
        --error-text: #f4a4a4;
        --breaking-bg: #3d1a1a;
        --breaking-border: #c62828;
        --breaking-label: #ff8a80;
        --warn-text: #e6c84a;
        --alert-text: #f4a4a4;
        --shadow: rgba(0, 0, 0, 0.3);
        --row-hover: rgba(255, 255, 255, 0.04);
        --table-row-border: rgba(255, 255, 255, 0.08);
      }}
    }}
    * {{
      box-sizing: border-box;
    }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      margin: 0;
      padding: 1rem;
      line-height: 1.4;
      color: var(--text);
      background: var(--bg);
    }}
    .breaking-news-banner {{
      background: var(--breaking-bg);
      border: 2px solid var(--breaking-border);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      margin-bottom: 1rem;
    }}
    .breaking-news-label {{
      font-weight: 700;
      font-size: 1rem;
      color: var(--breaking-label);
      margin-bottom: 0.35rem;
      text-transform: uppercase;
      letter-spacing: 0.03em;
    }}
    .breaking-news-body {{
      font-size: 0.95rem;
    }}
    .breaking-news-body p {{
      margin: 0.35rem 0 0;
    }}
    .breaking-news-body p:first-child {{
      margin-top: 0;
    }}
    header {{
      border-bottom: 1px solid var(--header-border);
      margin-bottom: 1rem;
    }}
    h1 {{
      margin: 0 0 0.15rem;
      font-size: 1.6rem;
      letter-spacing: -0.01em;
    }}
    h2 {{
      margin: 0;
      font-size: 1.05rem;
    }}
    h3 {{
      margin: 0.5rem 0 0.25rem;
      font-size: 0.95rem;
      color: var(--text-muted);
    }}
    .toc ul {{
      margin: 0;
      padding-left: 1.1rem;
      columns: 2;
      column-gap: 1.25rem;
    }}
    .toc li {{
      break-inside: avoid;
    }}
    @media (max-width: 480px) {{
      .toc ul {{
        columns: 1;
      }}
    }}
    .modules {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 1rem;
      align-items: stretch;
    }}
    .module {{
      border: 1px solid var(--border);
      padding: 0.85rem 1rem;
      margin: 0;
      border-radius: 8px;
      background: var(--module-bg);
      box-shadow: 0 1px 2px var(--shadow);
      display: flex;
      flex-direction: column;
      min-width: 0;
    }}
    .module > h2 {{
      padding-bottom: 0.4rem;
      margin-bottom: 0.4rem;
      border-bottom: 1px solid var(--border);
    }}
    .module > .meta {{
      margin: -0.15rem 0 0.5rem;
    }}
    .module--narrow {{
      grid-column: span 1;
    }}
    .module--full {{
      grid-column: 1 / -1;
    }}
    .module--stale {{
      border-left: 3px solid var(--stale-border);
      background: var(--module-bg);
    }}
    .provider-status {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.35rem 0.5rem;
      margin: 0.15rem 0 0.5rem;
    }}
    .status-badge {{
      display: inline-block;
      font-size: 0.65rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      padding: 0.1rem 0.35rem;
      border-radius: 3px;
      line-height: 1.3;
    }}
    .status-badge--stale {{
      background: var(--stale-badge-bg);
      color: var(--stale-badge-text);
      border: 1px solid var(--stale-border);
    }}
    .status--error {{
      color: var(--error-text);
      font-size: 0.75rem;
      margin: 0;
    }}
    .meta {{
      color: var(--text-muted);
      font-size: 0.7rem;
      margin-top: 0;
    }}
    .status {{
      color: var(--status-text);
      font-size: 0.8rem;
      margin-top: 0;
    }}

    .info {{
      color: var(--text-muted);
      font-size: 0.8rem;
      margin-top: 0;
    }}
    .info::before {{
      content: "ⓘ ";
    }}
    .info code {{
      background: var(--code-bg);
      padding: 0.2rem 0.4rem;
      border-radius: 4px;
    }}
    ul {{
      padding-left: 1.1rem;
      margin-top: 0.5rem;
    }}
    a {{
      color: var(--link);
      text-decoration: none;
    }}
    a:hover {{
      text-decoration: underline;
    }}
    th,
    td {{
      padding: 0.15rem 0.5rem;
      vertical-align: top;
    }}
    th {{
      text-align: left;
      font-weight: 600;
    }}
    .status-cell {{
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }}
    .status-green {{
      color: var(--text-muted);
    }}
    .status-yellow {{
      color: var(--warn-text);
      font-weight: 600;
    }}
    .status-red {{
      color: var(--alert-text);
      font-weight: 700;
    }}
    .module .status-table-wrap {{
      display: block;
      width: 100%;
      max-width: 100%;
      min-width: 0;
    }}
    .module table.status-table-compact {{
      width: 100%;
      max-width: 100%;
      font-size: 0.85rem;
      border-collapse: collapse;
      table-layout: auto;
    }}
    .module table.status-table-compact th {{
      color: var(--text-muted);
      font-weight: 600;
      border-bottom: 1px solid var(--border);
    }}
    .module table.status-table-compact th,
    .module table.status-table-compact td {{
      white-space: normal;
      overflow-wrap: break-word;
      word-break: break-word;
      padding: 0.18rem 0.4rem;
      vertical-align: top;
    }}
    .module table.status-table-compact .col-whole-words {{
      overflow-wrap: normal;
      word-break: normal;
    }}
    .module table.status-table-compact tbody tr + tr td {{
      border-top: 1px solid var(--table-row-border);
    }}
    .module table.status-table-compact tbody tr:hover td {{
      background: var(--row-hover);
    }}
    .module .info-td-num {{
      text-align: right;
      font-variant-numeric: tabular-nums;
    }}
    .module .info-module td.info-td-phone {{
      white-space: nowrap;
    }}
    .footer {{
      border-top: 1px solid var(--footer-border);
      color: var(--text-muted);
      font-size: 0.9rem;
      margin-top: 1rem;
    }}
    details {{
      margin: 0.5rem 0 0 0.5rem;
    }}
    .info-module .info-td-notes,
    .info-module .info-kicker {{
      color: var(--text-muted);
    }}
    .solid-waste-table tbody tr + tr td {{
      border-top-color: var(--table-row-border);
    }}
    @media (prefers-color-scheme: dark) {{
      .time-wheel .tw-hole {{
        fill: var(--bg);
      }}
      .time-wheel .tw-seg--day {{
        fill: #1a2a3a;
      }}
      .time-wheel .tw-label--inner,
      .time-wheel .tw-label--outer {{
        fill: var(--text);
      }}
      .time-wheel .tw-outer-label {{
        fill: var(--text-muted);
      }}
    }}
    @media (max-width: 720px) {{
      .modules {{
        grid-template-columns: 1fr;
      }}
    }}
  </style>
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
