"""Receipt-ordered rain comparison; never use later data to repair an earlier check."""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from .audit import distribution, read_response, utc_time
from .forecast_study import provenance
from .plan import DETAIL_STATIONS


def amount(row, key="precipitation"):
    value = row.get(key)
    return value if type(value) in (int, float) and 0 <= value < float("inf") else None


def window(details, stamp):
    rows = [details.get(stamp - offset * 600) for offset in range(6)]
    values = [amount(item[0]) if item else None for item in rows]
    return (sum(values) if all(v is not None for v in values) else None), rows


def study(snapshot, archive):
    details = defaultdict(dict)
    counts, official = Counter(), Counter()
    stations = defaultdict(Counter)
    ages = defaultdict(list)
    examples, latest = {}, []
    with closing(
        sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        for request in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r LEFT JOIN blobs b "
            "ON b.sha256=r.blob_sha256 WHERE job_id LIKE 'gott_details_%' "
            "OR job_id LIKE 'gott_latest_%' OR job_id IN ('official_10min','official_hour') "
            "ORDER BY finished,r.id"
        ):
            job = request["job_id"]
            if (
                not job.startswith("official")
                and int(job.rsplit("_", 1)[1]) not in DETAIL_STATIONS
            ):
                continue
            counts["polls"] += 1
            if (
                request["error"]
                or request["status"] != 200
                or request["truncated"]
                or not request["blob_sha256"]
            ):
                counts["transport_or_capture_failure"] += 1
                continue
            data = json.loads(read_response(request, archive))
            if isinstance(data, dict) and "status" in data:
                counts["provider_error_in_http_200"] += 1
                continue
            source = provenance(request)
            if job.startswith("official"):
                if not isinstance(data, list):
                    raise ValueError("Unexpected official shape")
                for row in data:
                    official[
                        f"{job}:r:{'number' if amount(row, 'r') is not None else 'null_or_invalid'}"
                    ] += 1
                    official[
                        f"{job}:r_raw:{'number' if amount(row, 'r_raw') is not None else 'null_or_invalid'}"
                    ] += 1
                continue
            sid = int(job.rsplit("_", 1)[1])
            if job.startswith("gott_details"):
                if not isinstance(data, list):
                    raise ValueError("Unexpected detail shape")
                for row in data:
                    if (
                        row.get("station") != sid
                        or utc_time(row.get("observationTime")) is None
                    ):
                        counts["invalid_detail_identity_or_time"] += 1
                        continue
                    stamp = utc_time(row["observationTime"]).timestamp()
                    previous = details[sid].get(stamp)
                    if previous and row.get("precipitation") != previous[0].get(
                        "precipitation"
                    ):
                        stations[sid]["same_time_amount_revisions"] += 1
                    details[sid][stamp] = (row, source)
                continue
            if not isinstance(data, dict) or data.get("station") != sid:
                counts["invalid_latest_identity"] += 1
                continue
            time = utc_time(data.get("observationTime"))
            if time is None:
                counts["invalid_latest_time"] += 1
                continue
            stamp = time.timestamp()
            value = amount(data)
            stations[sid]["latest_polls"] += 1
            ages[sid].append((request["finished"] - stamp) / 60)
            total, rows = window(details[sid], stamp)
            outcome = (
                "latest_unknown"
                if value is None
                else "incomplete_at_receipt"
                if total is None
                else "match_at_receipt"
                if abs(value - total) < 1e-6
                else "mismatch_at_receipt"
            )
            stations[sid][outcome] += 1
            latest.append((sid, stamp, value, total))
            label = f"{outcome}:{'wet' if value and value > 0 else 'dry_or_unknown'}"
            if label not in examples:
                examples[label] = {
                    "station": sid,
                    "latest": data,
                    "latest_source": source,
                    "detail_sum_at_receipt": total,
                    "details_at_receipt": [
                        {"row": item[0], "source": item[1]} if item else None
                        for item in rows
                    ],
                }
        for sid, stamp, value, original in latest:
            total, _ = window(details[sid], stamp)
            if value is not None and total is not None:
                stations[sid]["retrospective_complete_polls"] += 1
                stations[sid]["retrospective_matching_polls"] += (
                    abs(value - total) < 1e-6
                )
                stations[sid]["only_complete_later"] += original is None
    return {
        "method": "All relevant polls in receipt order. Six exact ten-minute detail timestamps, including endpoint; no missing-to-zero. Retrospective comparisons are separate and cannot justify runtime filling. Poll counts include repetitions. Ages describe latest row, not per-field publication time. Collector sampling gaps remain.",
        "counts": dict(counts),
        "official_fields": dict(official),
        "stations": {
            str(s): {**stations[s], "latest_age_minutes": distribution(ages[s])}
            for s in DETAIL_STATIONS
        },
    }, examples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "archive", "output", "examples"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    report, examples = study(args.snapshot, args.archive)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    args.examples.write_text(json.dumps(examples, indent=2) + "\n")


if __name__ == "__main__":
    main()
