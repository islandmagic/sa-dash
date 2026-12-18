import html
from datetime import datetime, timedelta, timezone

from src.event import outage_threshold
from src.scrape.base import fetch_json, now_iso
from src.scrape.status import power_status


KIUC_URL = "https://kiuc.outagemap.coop"
KIUC_SUMMARY_URL = (
    "https://outagemap-data.cloud.coop/kiuc/Hosted_Outage_Map/summary.json"
)

ZIP_ORDER = [
    ("96714", "Hanalei"),
    ("96722", "Princeville"),
    ("96754", "Kilauea"),
    ("96703", "Anahola"),
    ("96751", "Kealia"),
    ("96746", "Kapaa"),
    ("96766", "Lihue"),
    ("96756", "Koloa"),
    ("96765", "Lawai"),
    ("96741", "Kalaheo"),
    ("96705", "Eleele"),
    ("96716", "Hanapepe"),
    ("96769", "Makaweli"),
    ("96747", "Kaumakani"),
    ("96796", "Waimea"),
    ("96752", "Kekaha"),
]

ZIP_NAME = {zip_code: name for zip_code, name in ZIP_ORDER}
ZIP_INDEX = {zip_code: index for index, (zip_code, _) in enumerate(ZIP_ORDER)}


def _parse_ts(epoch_ms: int | None) -> datetime | None:
    if not epoch_ms:
        return None
    return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone(timedelta(hours=-10)))


def _extract_zip_rows(summary: dict) -> list[tuple[str, str, int, int, float]]:
    region_sets = summary.get("regionDataSets", [])
    for dataset in region_sets:
        if dataset.get("id") == "omszip":
            rows = []
            for region in dataset.get("regions", []):
                zip_code = region.get("id")
                number_out = region.get("numberOut", 0)
                number_served = region.get("numberServed", 0)
                if not zip_code:
                    continue
                name = ZIP_NAME.get(zip_code, "Unknown")
                pct_out = (number_out / number_served * 100) if number_served else 0.0
                rows.append((zip_code, name, number_out, number_served, pct_out))
            rows.sort(key=lambda row: ZIP_INDEX.get(row[0], 999))
            return rows
    return []


def _pct_class(pct_out: float) -> str:
    if pct_out <= 1:
        return "status-green"
    if pct_out <= 30:
        return "status-yellow"
    return "status-red"


def _age(delta: timedelta) -> str:
    hours = int(delta.total_seconds() // 3600)
    return f"{hours // 24}d" if hours >= 48 else f"{max(hours, 0)}h"


def _digest_lines(
    rows: list[tuple[str, str, int, int, float]],
    outages: list[dict],
    total_out: int,
    total_served: int,
    last_update: datetime | None,
    max_towns: int = 8,
) -> list[str]:
    """Total, longest unplanned outage, then only the towns with customers out."""
    pct = f" ({total_out / total_served * 100:.1f}%)" if total_served else ""
    head = f"{total_out:,} out of {total_served:,}{pct}" if total_served else f"{total_out:,} out"
    starts = [
        _parse_ts(o.get("timeOff")) for o in outages if not o.get("planned") and o.get("timeOff")
    ]
    starts = [t for t in starts if t]
    if starts and last_update:
        head += f", longest out {_age(last_update - min(starts))}"
    lines = [head]
    hit = sorted((r for r in rows if r[2] > 0), key=lambda r: r[4], reverse=True)
    towns = [f"{name} {affected}/{served} {pct_out:.0f}%" for _, name, affected, served, pct_out in hit]
    if towns:
        extra = f"; +{len(towns) - max_towns} more" if len(towns) > max_towns else ""
        lines.append("; ".join(towns[:max_towns]) + extra)
    return lines


def scrape() -> dict:
    summary = fetch_json(KIUC_SUMMARY_URL)
    link_label = "KIUC Outage Center"

    rows = _extract_zip_rows(summary)
    last_update = _parse_ts(summary.get("lastUpdate"))
    total_served = summary.get("totalServed")
    outages = summary.get("outages", [])
    total_out = sum(outage.get("nbrOut", 0) for outage in outages)
    parts = []

    if rows:
        table_rows = "".join(
            "<tr>"
            f"<td>{html.escape(name)}</td>"
            f"<td class=\"status-cell {_pct_class(pct_out)}\">{affected} ({pct_out:.0f}%)</td>"
            "</tr>"
            for zip_code, name, affected, served, pct_out in rows
        )
        parts.append(
            f"<h3>{total_out or 0} Outages</h3>"
            "<table>"
            "<thead><tr>"
            "<th>Area</th><th>Outage</th>"
            "</tr></thead>"
            f"<tbody>{table_rows}</tbody></table>"
        )
    else:
        parts.append("<p>Status data unavailable.</p>")

    block_html = "".join(parts)

    text_lines = _digest_lines(rows, outages, int(total_out or 0), int(total_served or 0), last_update)

    return {
        "id": "kiuc",
        "label": f"Power (<a href=\"{KIUC_URL}\">KIUC</a>)",
        "retrieved_at": last_update.replace(microsecond=0).isoformat() if last_update else None,
        "source_urls": [KIUC_URL, KIUC_SUMMARY_URL],
        "html": block_html,
        "text": "\n".join(text_lines),
        "error": None,
        "stale": False,
        "status": power_status(
            int(total_out or 0) if rows else 0,
            int(total_served or 0) if rows else 0,
            outage_threshold(int(total_served or 0)),
            last_update,
        ),
        "signals": {
            "customers_out": int(total_out or 0),
            "customers_served": int(total_served or 0) if total_served else 0,
        },
    }
