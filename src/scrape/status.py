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
