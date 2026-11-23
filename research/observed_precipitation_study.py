"""Receipt-ordered rain comparison; never use later data to repair an earlier check."""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .audit import distribution, read_response, utc_time
from .forecast_study import provenance
from .plan import DETAIL_STATIONS


def amount(row, key="precipitation"):
    value = row.get(key)
    return value if type(value) in (int, float) and 0 <= value < float("inf") else None


def value_kind(row, key="precipitation"):
    """Separate absence, explicit null and suspect numbers from measured zero."""
    if key not in row:
        return "missing"
    if row[key] is None:
        return "null"
    value = amount(row, key)
    return "invalid" if value is None else "zero" if value == 0 else "positive"


def window(details, stamp):
    rows = [details.get(stamp - offset * 600) for offset in range(6)]
    values = [amount(item[0]) if item else None for item in rows]
    return (sum(values) if all(v is not None for v in values) else None), rows


def study(snapshot, archive, *, station_ids=DETAIL_STATIONS):
    details = defaultdict(dict)
    counts, official = Counter(), Counter()
    stations = defaultdict(Counter)
    ages = defaultdict(list)
    match_ages = defaultdict(list)
    numeric_ages, unknown_ages, retrospective_ages = (
        defaultdict(list) for _ in range(3)
    )
    counter_drops = []
    unique = defaultdict(lambda: defaultdict(set))
    kinds, detail_shapes = Counter(), Counter()
    query_ages = defaultdict(list)
    previous_latest, previous_hours, previous_counters = {}, {}, {}
    examples, latest = {}, []
    seen_station_ids = set()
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
            if not job.startswith("official"):
                sid = int(job.rsplit("_", 1)[1])
                if station_ids is not None and sid not in station_ids:
                    continue
                seen_station_ids.add(sid)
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
                counts["official_response_polls"] += 1
                for row in data:
                    for field in ("r", "r_raw"):
                        kinds[f"{job}:{field}:{value_kind(row, field)}"] += 1
                    official[
                        f"{job}:r:{'number' if amount(row, 'r') is not None else 'null_or_invalid'}"
                    ] += 1
                    official[
                        f"{job}:r_raw:{'number' if amount(row, 'r_raw') is not None else 'null_or_invalid'}"
                    ] += 1
                    if job == "official_10min":
                        sid, stamp = row.get("station"), utc_time(row.get("time"))
                        counter = amount(row, "r_raw")
                        if stamp is not None and counter is not None:
                            old = previous_counters.get(sid)
                            if old and stamp > old[0] and counter < old[1]:
                                drop = old[1] - counter
                                counter_drops.append(drop)
                                counts["counter_decrease_on_newer_time"] += 1
                                case = {
                                    "station": sid,
                                    "before": old[2],
                                    "before_source": old[3],
                                    "after": {
                                        k: row.get(k)
                                        for k in ("station", "time", "r", "r_raw")
                                    },
                                    "after_source": source,
                                    "raw_counter_decrease": drop,
                                }
                                examples.setdefault("counter_decrease", case)
                                if drop > examples.get(
                                    "largest_counter_decrease", {}
                                ).get("raw_counter_decrease", -1):
                                    examples["largest_counter_decrease"] = case
                            if old is None or stamp >= old[0]:
                                previous_counters[sid] = (
                                    stamp,
                                    counter,
                                    {
                                        k: row.get(k)
                                        for k in ("station", "time", "r", "r_raw")
                                    },
                                    source,
                                )
                continue
            sid = int(job.rsplit("_", 1)[1])
            if job.startswith("gott_details"):
                if not isinstance(data, list):
                    raise ValueError("Unexpected detail shape")
                counts["detail_response_polls"] += 1
                hour = parse_qs(urlsplit(request["url"]).query).get("hour", [None])[0]
                if (end := utc_time(hour)) is not None:
                    query_ages[job.split("_")[2]].append(
                        (request["finished"] - end.timestamp()) / 60
                    )
                stamps = set()
                detail_shapes[f"rows:{len(data)}"] += 1
                for row in data:
                    if (
                        row.get("station") != sid
                        or utc_time(row.get("observationTime")) is None
                    ):
                        counts["invalid_detail_identity_or_time"] += 1
                        continue
                    stamp = utc_time(row["observationTime"]).timestamp()
                    stamps.add(stamp)
                    kinds[f"gott_details:precipitation:{value_kind(row)}"] += 1
                    kinds[
                        f"gott_details:accumulatedPrecipitation:{value_kind(row, 'accumulatedPrecipitation')}"
                    ] += 1
                    previous = details[sid].get(stamp)
                    if previous and row.get("precipitation") != previous[0].get(
                        "precipitation"
                    ):
                        stations[sid]["same_time_amount_revisions"] += 1
                    details[sid][stamp] = (row, source)
                previous = previous_hours.get((sid, hour))
                if previous is not None and previous - stamps:
                    counts["detail_replies_omitting_previously_seen_times"] += 1
                    examples.setdefault(
                        "detail_omission",
                        {
                            "station": sid,
                            "hour": hour,
                            "source": source,
                            "omitted_times": [
                                datetime.fromtimestamp(s, UTC).isoformat()
                                for s in sorted(previous - stamps)
                            ],
                            "returned_rows": data,
                        },
                    )
                    # A replacement reply for the same requested hour must not
                    # leave withdrawn rows available to a later completeness test.
                    for stamp in previous - stamps:
                        details[sid].pop(stamp, None)
                previous_hours[sid, hour] = stamps
                continue
            if not isinstance(data, dict) or data.get("station") != sid:
                counts["invalid_latest_identity"] += 1
                continue
            time = utc_time(data.get("observationTime"))
            if time is None:
                counts["invalid_latest_time"] += 1
                continue
            stamp = time.timestamp()
            counts["latest_response_polls"] += 1
            value = amount(data)
            kinds[f"gott_latest:precipitation:{value_kind(data)}"] += 1
            stations[sid]["latest_polls"] += 1
            age = (request["finished"] - stamp) / 60
            ages[sid].append(age)
            (unknown_ages if value is None else numeric_ages)[sid].append(age)
            if sid == 1474 and value is not None and age > 30:
                case = examples.get("old_numeric_latest_1474")
                if case is None or age > case["row_age_minutes"]:
                    examples["old_numeric_latest_1474"] = {
                        "station": sid,
                        "latest": data,
                        "latest_source": source,
                        "row_age_minutes": age,
                    }
            unique[sid]["latest_end_times"].add(stamp)
            old = previous_latest.get(sid)
            if (
                old
                and stamp == old[0]
                and (value_kind(data), data.get("precipitation"))
                != (value_kind(old[1]), old[1].get("precipitation"))
            ):
                stations[sid]["latest_same_time_rain_revisions"] += 1
                transition = f"{value_kind(old[1])}->{value_kind(data)}"
                stations[sid][f"latest_revision:{transition}"] += 1
                examples.setdefault(
                    "latest_same_time_revision",
                    {
                        "station": sid,
                        "before": old[1],
                        "before_source": old[2],
                        "after": data,
                        "after_source": source,
                    },
                )
            if old and stamp < old[0]:
                stations[sid]["latest_time_regressions"] += 1
                examples.setdefault(
                    "latest_time_regression",
                    {
                        "station": sid,
                        "before": old[1],
                        "before_source": old[2],
                        "after": data,
                        "after_source": source,
                    },
                )
            previous_latest[sid] = stamp, data, source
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
            if outcome == "match_at_receipt":
                match_ages[sid].append(age)
                unique[sid]["matching_end_times"].add(stamp)
                unique[sid][
                    "wet_matching_end_times" if value > 0 else "dry_matching_end_times"
                ].add(stamp)
                stations[sid]["wet_matches" if value > 0 else "dry_matches"] += 1
                if age > 30:
                    stations[sid]["matches_older_than_30_minutes"] += 1
                if age > 60:
                    stations[sid]["matches_older_than_60_minutes"] += 1
                if age < 0:
                    stations[sid]["future_dated_matches"] += 1
            latest.append((sid, stamp, value, total, age))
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
            if outcome == "match_at_receipt" and age > 60:
                examples.setdefault(
                    "old_matching_window",
                    {
                        **examples[label],
                        "station": sid,
                        "latest": data,
                        "latest_source": source,
                        "age_minutes": age,
                        "detail_sum_at_receipt": total,
                        "details_at_receipt": [
                            {"row": item[0], "source": item[1]} for item in rows
                        ],
                    },
                )
        for sid, stamp, value, original, age in latest:
            total, _ = window(details[sid], stamp)
            if value is not None and total is not None:
                stations[sid]["retrospective_complete_polls"] += 1
                stations[sid]["retrospective_matching_polls"] += (
                    abs(value - total) < 1e-6
                )
                stations[sid]["only_complete_later"] += original is None
                retrospective_ages[sid].append(age)
        cutoff = db.execute("SELECT MAX(finished) FROM requests").fetchone()[0]
    return {
        "cutoff_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "method": "Official batch polls plus website latest/detail polls for the selected stations, in receipt order. Six exact ten-minute detail timestamps, including endpoint; no missing-to-zero. Replacements of a queried detail hour withdraw omitted readings. Retrospective comparisons are separate and cannot justify runtime filling. Poll counts include repetitions; unique periods count station/end time, not independent rain events. Ages describe latest row, not per-field publication time. The 30/60-minute age bins are evidence summaries, not proposed expiry policy. Counter decreases compare successive nonnegative numeric samples with advancing source times, not inferred resets. Collector sampling gaps remain.",
        "counts": dict(counts),
        "official_fields": dict(official),
        "value_kinds": dict(sorted(kinds.items())),
        "detail_response_lengths": dict(sorted(detail_shapes.items())),
        "successful_detail_query_minutes_after_requested_end": {
            label: distribution(values) for label, values in sorted(query_ages.items())
        },
        "raw_counter_decreases": distribution(counter_drops),
        "stations": {
            str(s): {
                **stations[s],
                "latest_age_minutes": distribution(ages[s]),
                "matching_row_age_minutes": distribution(match_ages[s]),
                "numeric_rain_row_age_minutes": distribution(numeric_ages[s]),
                "unknown_rain_row_age_minutes": distribution(unknown_ages[s]),
                "retrospectively_complete_row_age_minutes": distribution(
                    retrospective_ages[s]
                ),
                "unique_periods": {k: len(v) for k, v in unique[s].items()},
            }
            for s in (sorted(seen_station_ids) if station_ids is None else station_ids)
        },
    }, examples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "archive", "output", "examples"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument(
        "--all-stations",
        action="store_true",
        help="Include the full campaign station set",
    )
    args = parser.parse_args()
    report, examples = study(
        args.snapshot,
        args.archive,
        station_ids=None if args.all_stations else DETAIL_STATIONS,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    args.examples.write_text(json.dumps(examples, indent=2) + "\n")


if __name__ == "__main__":
    main()
