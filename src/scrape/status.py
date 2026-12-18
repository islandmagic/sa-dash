"""One-line module status for the summary strip and collapsed sections.

Levels: ok, warn, alert, unknown, or info for modules that only describe
themselves. Use unknown whenever data is missing: never report a false all-clear.
"""

from __future__ import annotations

import datetime as dt

HST = dt.timezone(dt.timedelta(hours=-10))


def make_status(level: str, summary: str) -> dict[str, str]:
    return {"level": level, "summary": summary}


def plural(count: int, noun: str) -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def weather_status(events: list[str] | None, temperature: str = "") -> dict[str, str]:
    """`events` is None when the alerts request failed."""
    if events is None:
        return make_status("unknown", "Alerts unavailable")

    def rank(event: str) -> int:
        if event.startswith("Tsunami"):
            return 3
        if event.endswith("Warning"):
            return 2 if event == "High Surf Warning" else 3
        return 2 if event.endswith(("Watch", "Advisory")) else 1

    if not events:
        return make_status("ok", f"{temperature}, no hazards" if temperature else "No hazards")
    top = max(events, key=rank)
    more = f" +{len(events) - 1}" if len(events) > 1 else ""
    level = {3: "alert", 2: "warn", 1: "ok"}[rank(top)]
    return make_status(level, f"{top}{more}")


def tropical_status(
    cp_active: bool, ep_active: bool, has_data: bool = True
) -> dict[str, str]:
    if cp_active:
        return make_status("alert", "Active in Central Pacific")
    if not has_data:
        return make_status("unknown", "No data")
    if ep_active:
        return make_status("warn", "Active in Eastern Pacific")
    return make_status("ok", "None active")


def power_status(
    customers_out: int,
    served: int,
    threshold: int,
    updated: dt.datetime | None,
    now: dt.datetime | None = None,
) -> dict[str, str]:
    summary = f"{customers_out:,} out"
    if customers_out >= threshold:
        return make_status("alert", summary)
    if served and customers_out / served > 0.01:
        return make_status("warn", summary)
    now = now or dt.datetime.now(tz=HST)
    if not served or updated is None:
        return make_status("unknown", "No data")
    if now - updated > dt.timedelta(hours=3):
        return make_status("unknown", f"{summary} at {updated.astimezone(HST):%m-%d %H:%M}")
    return make_status("ok", summary)


def water_status(items: list[dict], now: dt.datetime | None = None) -> dict[str, str]:
    """The page always lists past notices, so an empty list means it wasn't read."""
    if not items:
        return make_status("unknown", "No data")
    cutoff = (now or dt.datetime.now(tz=HST)).astimezone(HST) - dt.timedelta(hours=72)
    oldest = cutoff.strftime("%Y-%m-%d %H:%M")
    active = [
        item
        for item in items
        if "restored" not in (item.get("summary") or "").lower()
        and (item.get("published_date") or "9999")[:16] >= oldest
    ]
    if active:
        return make_status("warn", plural(len(active), "recent notice"))
    return make_status("ok", "No active notices")


def town_status(rows: list[dict]) -> dict[str, str]:
    """Mobile carrier status from per-town rows."""
    states = [row.get("status") for row in rows]
    outages, degraded = states.count("Outage"), states.count("Degraded")
    unknown = len(states) - outages - degraded - states.count("OK")
    if outages:
        extra = f", {degraded} degraded" if degraded else ""
        return make_status("alert", plural(outages, "outage") + extra)
    if degraded:
        return make_status("warn", f"{degraded} degraded")
    if unknown or not states:
        return make_status("unknown", "No data")
    return make_status("ok", "No outages")


def roads_status(classes: list[str]) -> dict[str, str]:
    """From the status class of each road and harbor."""
    closed, limited = classes.count("status-red"), classes.count("status-yellow")
    if closed:
        return make_status("alert", plural(closed, "closure"))
    if limited:
        return make_status("warn", plural(limited, "restriction"))
    if not classes or "" in classes:
        return make_status("unknown", "No data" if not classes else "Unclear, see table")
    return make_status("ok", "All open")


def rivers_status(flood: list[str | None], has_levels: bool) -> dict[str, str]:
    if "Major" in flood:
        return make_status("alert", "Major flooding")
    if "Minor" in flood:
        return make_status("warn", "Minor flooding")
    if not has_levels:
        return make_status("unknown", "No data")
    return make_status("ok", "Below flood stage")


def display_status(provider: dict) -> tuple[str, str]:
    """(level, summary) to display. Old or missing data never counts as ok."""
    status = provider.get("status") or {}
    level = status.get("level") or "unknown"
    summary = str(status.get("summary") or "No data")
    if provider.get("stale"):
        summary = f"{summary} (stale)" if status else "No data"
        if level not in {"warn", "alert"}:
            level = "unknown"
    return level, summary


def waste_status(rows: list[dict]) -> dict[str, str]:
    """Solid waste sites: anything short of full service counts as limited."""
    if not rows:
        return make_status("unknown", "No data")
    states = [(r.get("status") or "").lower() for r in rows]
    unread = sum(1 for s in states if not s or "unavailable" in s and s.startswith("status"))
    closed = sum(1 for s in states if "closed" in s)
    limited = len(states) - unread - closed - sum(1 for s in states if s.startswith("all services"))
    if closed:
        return make_status("warn", plural(closed, "site") + " closed")
    if limited:
        return make_status("warn", plural(limited, "site") + " limited")
    if unread:
        return make_status("unknown", plural(unread, "site") + " unreadable")
    return make_status("ok", "All services")


def recovery_status(sites: list[dict]) -> dict[str, str]:
    if not sites:
        return make_status("unknown", "No data")
    closed = [s for s in sites if s.get("status") == "closed"]
    if closed:
        return make_status("warn", plural(len(closed), "site") + " closed")
    return make_status("ok", "Sites open")


def _board_recent(entry: dict, now: dt.datetime, days: int) -> bool:
    at = entry.get("at") or ""
    try:
        when = dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=HST)
    return now - when <= dt.timedelta(days=days)


def active_board(
    board: dict[str, dict], now: dt.datetime | None = None, days: int = 7
) -> dict[str, dict]:
    """County status-board facts from the last `days` that still describe a problem."""
    now = (now or dt.datetime.now(tz=HST)).astimezone(HST)
    active = {}
    for key, entry in (board or {}).items():
        if not _board_recent(entry, now, days):
            continue
        value = entry.get("value")
        if isinstance(value, str) and value in {"canceled", "lifted", "open"}:
            continue
        active[key] = entry
    return active


def county_status(board: dict[str, dict], has_data: bool, now: dt.datetime | None = None) -> dict[str, str]:
    if not has_data:
        return make_status("unknown", "No data")
    active = active_board(board, now)
    closures = len((active.get("road_closures") or {}).get("value") or [])
    boil = sum(1 for key in active if key.startswith("boil_water:"))
    bits = []
    if closures:
        bits.append(plural(closures, "road closure"))
    if boil:
        bits.append(plural(boil, "boil-water notice"))
    if bits:
        return make_status("warn", ", ".join(bits))
    if active:
        return make_status("warn", plural(len(active), "notice"))
    return make_status("ok", "No active notices")


def town_digest(carrier: str, rows: list[dict]) -> str:
    """'Verizon outage: Lihue (ETR ...); degraded: Kapaa' or 'Verizon: all OK'."""
    if not rows:
        return f"{carrier}: no data"
    groups: dict[str, list[str]] = {}
    for row in rows:
        status = row.get("status") or "Unknown"
        if status == "OK":
            continue
        etr = f" (ETR {row['etr']})" if row.get("etr") else ""
        groups.setdefault(status.lower(), []).append(f"{row['town']}{etr}")
    if not groups:
        return f"{carrier}: all OK"
    order = ["outage", "degraded", "unknown"]
    parts = [f"{k}: {', '.join(groups[k])}" for k in sorted(groups, key=lambda k: (order.index(k) if k in order else 9, k))]
    return f"{carrier} " + "; ".join(parts)
