"""Offline forecast rain evidence; point spacing is not itself an interval contract."""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from .audit import read_response
from .forecast_page_evidence import PageData
from .forecast_study import inspect_chart, provenance, timestamp, value_kind


def amount_kind(row):
    kind = value_kind(row, "precipitation")
    if kind != "numeric":
        return kind
    value = row["precipitation"]
    return "negative" if value < 0 else "positive" if value > 0 else "zero"


def page_comparison(station, chart):
    """Compare products from ONE page; do not mix captures or fill values."""
    points, issues = inspect_chart(chart)
    if issues.keys() - {"identical_overlap"}:
        raise ValueError("conflicting or malformed chart")
    days, selected = [], []
    for day in station["dailyForecasts"]:
        rows = day["hourlyForecasts"]
        amounts = [r.get("precipitation") for r in rows]
        complete_values = all(amount_kind(r) in {"zero", "positive"} for r in rows)
        # No zero substitution: even one absent/null/invalid amount loses the sum.
        total = (
            sum((Decimal(str(v)) for v in amounts), Decimal(0))
            if rows and complete_values
            else None
        )
        start = timestamp(day["forecastDate"])
        matched, mismatched, absent = 0, 0, 0
        wet, spacing = [], Counter()
        previous = None
        for row in rows:
            stamp = timestamp(row["forecastTime"])
            if stamp is None or start is None:
                raise ValueError("invalid page time")
            source = points.get(stamp)
            if source is None:
                absent += 1
            elif source.get("precipitation") == row.get("precipitation"):
                matched += 1
            else:
                mismatched += 1
            if previous is not None:
                spacing[str((stamp - previous).total_seconds() / 3600)] += 1
            previous = stamp
            if amount_kind(row) == "positive":
                wet.append(
                    {
                        "forecastTime": row["forecastTime"],
                        "forecastDate": row["forecastDate"],
                        "precipitation": row["precipitation"],
                        "chart_point": source,
                    }
                )
        record = {
            "forecast_date": day["forecastDate"],
            "point_count": len(rows),
            "first_valid_time": rows[0]["forecastTime"] if rows else None,
            "last_valid_time": rows[-1]["forecastTime"] if rows else None,
            "provider_total": day.get("precipitation"),
            "unweighted_sum": float(total) if total is not None else None,
            "sum_matches": total is not None
            and amount_kind(day) in {"positive", "zero"}
            and total == Decimal(str(day["precipitation"])),
            "chart_matches": matched,
            "chart_mismatches": mismatched,
            "chart_absent": absent,
            "within_day_steps_hours": dict(spacing),
        }
        days.append(record)
        if wet:
            selected.append({**record, "wet_rows": wet})
    return days, selected


def study(snapshot, archive):
    counts, kinds, profiles = Counter(), Counter(), Counter()
    examples, seen, stations = {}, set(), set()
    with closing(
        sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        jobs = {}
        for row in db.execute("SELECT * FROM jobs"):
            job = json.loads(row["definition"])
            if job["kind"] == "gott_forecast":
                jobs[row["id"]] = job["station_ids"][0]
        for request in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r LEFT JOIN blobs b "
            "ON b.sha256=r.blob_sha256 ORDER BY finished,r.id"
        ):
            if request["job_id"] not in jobs:
                continue
            station = jobs[request["job_id"]]
            stations.add(station)
            counts["polls"] += 1
            if (
                request["error"]
                or request["status"] != 200
                or request["truncated"]
                or not request["blob_sha256"]
            ):
                counts["transport_http_or_capture_failure"] += 1
                continue
            key = (station, request["blob_sha256"])
            if key in seen:
                counts["repeated_station_body"] += 1
                continue
            seen.add(key)
            data = json.loads(read_response(request, archive))
            points, issues = inspect_chart(data)
            if issues.keys() - {"identical_overlap"}:
                raise ValueError(f"Unreviewed structure in request {request['id']}")
            counts["distinct_valid_station_bodies"] += 1
            counts["identical_overlap"] += issues.get("identical_overlap", 0)
            if not points:
                counts["empty_station_bodies"] += 1
            previous = None
            for stamp, row in sorted(points.items()):
                kind = amount_kind(row)
                kinds[kind] += 1
                model = row.get("model")
                step = (
                    (stamp - previous[0]).total_seconds() / 3600 if previous else None
                )
                profile = f"{model}:{step}:{kind}"
                profiles[profile] += 1
                if kind == "positive" and previous:
                    label = f"wet_{model}_{step:g}h"
                    if label not in examples:
                        examples[label] = {
                            **provenance(request),
                            "station_id": station,
                            "previous": previous[1],
                            "point": row,
                        }
                previous = stamp, row
        cutoff = db.execute("SELECT MAX(finished) FROM requests").fetchone()[0]
    return {
        "cutoff_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "station_count": len(stations),
        "counts": dict(counts),
        "amount_kinds": dict(kinds),
        "model_step_amount_counts": dict(sorted(profiles.items())),
        "method": "All chart polls accounted for; field/step counts use distinct station/body pairs. "
        "Overlapping arrays deduplicated. Steps describe spacing, not validated accumulation windows. "
        "Raw body hashes/sizes verified. No live requests or observation/forecast mixing.",
    }, examples


def page_evidence(path, url):
    body = path.read_bytes()
    parser = PageData()
    parser.feed(body.decode())
    data = json.loads("".join(parser.parts))
    props = data["props"]["pageProps"]
    station = props["stationForecast"]
    days, examples = page_comparison(station, props["highchartData"])
    source = {
        "url": url,
        "body_sha256": hashlib.sha256(body).hexdigest(),
        "build_id": data["buildId"],
        "station_id": station["stationId"],
    }
    return {**source, "days": days}, {**source, "examples": examples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "archive", "output", "examples"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument(
        "--page", action="append", nargs=2, metavar=("PATH", "URL"), default=[]
    )
    args = parser.parse_args()
    report, examples = study(args.snapshot, args.archive)
    pages, page_examples = [], []
    for path, url in args.page:
        summary, fixture = page_evidence(Path(path), url)
        pages.append(summary)
        page_examples.append(fixture)
    report["pages"] = pages
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    args.examples.write_text(
        json.dumps({"archive": examples, "pages": page_examples}, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
