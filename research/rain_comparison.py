"""Compare saved website totals with same-hour details and official observations."""

import argparse
import csv
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .audit import distribution, read_response, utc_time
from .observed_precipitation_study import amount, value_kind

SOURCES = ("website_table", "website_detail", "website_latest", "official_hour")


def iso(stamp):
    return datetime.fromtimestamp(stamp, UTC).isoformat()


def epoch(value):
    stamp = utc_time(value)
    return stamp.timestamp() if stamp is not None else None


def detail_total(rows, station, end):
    """Do not combine revisions or mistake extra, partial or null rows for coverage."""
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return "invalid_response", None
    expected = {end - i * 600 for i in range(6)}
    indexed = {}
    for row in rows:
        stamp = epoch(row.get("observationTime"))
        if row.get("station") != station or stamp not in expected or stamp in indexed:
            return "invalid_rows", None
        indexed[stamp] = amount(row)
    if set(indexed) != expected or None in indexed.values():
        return "incomplete", None
    return "amount", round(sum(indexed.values()), 9)


def observation(state, value, receipt, end, request_id):
    if value is not None and receipt < end:
        state = "future_labelled"
    return {
        "state": state,
        "mm": value,
        "received_utc": iso(receipt),
        "lag_minutes": round((receipt - end) / 60, 3),
        "request_id": request_id,
    }


def rainfall(row, field="precipitation"):
    kind = value_kind(row, field)
    return ("amount" if kind in {"positive", "zero"} else kind), amount(row, field)


def replay(snapshot, archive, *, since, through=None):
    hours = defaultdict(lambda: defaultdict(list))
    counts = Counter()
    last = None

    with closing(
        sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        for request in db.execute(
            "SELECT r.*, b.path, b.raw_bytes FROM requests r "
            "LEFT JOIN blobs b ON b.sha256=r.blob_sha256 WHERE finished>=? "
            "AND (? IS NULL OR finished<=?) AND (job_id='official_hour' OR "
            "job_id GLOB 'website_observation_page_*' OR job_id GLOB 'gott_details_*' "
            "OR job_id GLOB 'gott_latest_*') ORDER BY finished,r.id",
            (since, through, through),
        ):
            got = last = request["finished"]
            job, request_id = request["job_id"], request["id"]
            source = (
                "official_hour"
                if job == "official_hour"
                else "website_table"
                if job.startswith("website_")
                else "website_detail"
                if job.startswith("gott_details_")
                else "website_latest"
            )
            counts[f"{source}:attempts"] += 1
            if request["error"] or request["truncated"] or not request["blob_sha256"]:
                counts[f"{source}:transport_or_capture_failure"] += 1
                continue
            if request["status"] != 200:
                counts[f"{source}:http_{request['status']}"] += 1
                continue
            # Corrupt archives fail the study instead of losing an input silently.
            body = read_response(request, archive)
            try:
                data = json.loads(body)
            except ValueError:
                counts[f"{source}:invalid_json"] += 1
                continue
            if (
                isinstance(data, dict)
                and type(data.get("status")) is int
                and data["status"] >= 400
            ):
                counts[f"{source}:provider_{data['status']}"] += 1
                continue

            def add(
                station,
                end,
                state,
                value,
                *,
                source=source,
                got=got,
                request_id=request_id,
            ):
                if (
                    end is None
                    or end % 3600
                    or end < since
                    or (through is not None and end > through)
                ):
                    return
                events = hours[station, end][source]
                event = observation(state, value, got, end, request_id)
                if events and (event["state"], value) == (
                    events[-1]["state"],
                    events[-1]["mm"],
                ):
                    return
                events.append(event)

            if source == "official_hour":
                if not isinstance(data, list):
                    counts[f"{source}:invalid_product"] += 1
                    continue
                for row in data:
                    if isinstance(row, dict) and type(row.get("station")) is int:
                        add(row["station"], epoch(row.get("time")), *rainfall(row, "r"))
                continue
            station = int(job.rsplit("_", 1)[1])
            if source == "website_detail":
                end = epoch(
                    parse_qs(urlsplit(request["url"]).query).get("hour", [None])[0]
                )
                if end is not None:
                    add(station, end, *detail_total(data, station, end))
            elif source == "website_table":
                if not isinstance(data, dict) or not isinstance(
                    data.get("pageProps"), dict
                ):
                    counts[f"{source}:invalid_product"] += 1
                    continue
                props = data["pageProps"]
                product = props.get("stationObservation")
                if not isinstance(product, dict) or product.get("stationId") != station:
                    counts[f"{source}:missing_or_wrong_station"] += 1
                    continue
                days = product.get("dailyObservations")
                if not isinstance(days, list) or any(
                    not isinstance(day, dict)
                    or not isinstance(day.get("hourlyObservations"), list)
                    for day in days
                ):
                    counts[f"{source}:invalid_product"] += 1
                    continue
                recent_end = got // 3600 * 3600
                rows = defaultdict(list)
                for day in days:
                    for row in day["hourlyObservations"]:
                        if isinstance(row, dict):
                            rows[epoch(row.get("observationTime"))].append(
                                rainfall(row)
                            )
                for end, readings in rows.items():
                    add(
                        station,
                        end,
                        *(
                            readings[0]
                            if all(r == readings[0] for r in readings)
                            else ("conflicting_rows", None)
                        ),
                    )
                if recent_end not in rows:
                    add(station, recent_end, "row_missing", None)
            elif isinstance(data, dict) and data.get("station") == station:
                add(station, epoch(data.get("observationTime")), *rainfall(data))
            else:
                counts[f"{source}:missing_or_wrong_station"] += 1

    return summarize(hours, counts, since, last)


def summarize(hours, counts, since, last):
    rows, timeline = [], []
    comparisons = Counter()
    first_lags = defaultdict(list)
    for (station, end), sources in sorted(hours.items()):
        row = {"station_id": station, "start_utc": iso(end - 3600), "end_utc": iso(end)}
        first, latest = {}, {}
        for source in SOURCES:
            events = sources.get(source, [])
            numbers = [e for e in events if e["state"] == "amount"]
            if numbers:
                first[source] = numbers[0]
                first_lags[source].append(numbers[0]["lag_minutes"])
            head = events[-1] if events else None
            if head and head["state"] == "amount":
                latest[source] = head
            zero_to_wet = any(a["mm"] == 0 < b["mm"] for a, b in pairwise(numbers))
            comparisons[f"{source}:zero_to_wet_hours"] += zero_to_wet
            changed = sum(a["mm"] != b["mm"] for a, b in pairwise(numbers))
            comparisons[f"{source}:numeric_revisions"] += changed
            row.update(
                {
                    f"{source}_first_mm": first.get(source, {}).get("mm"),
                    f"{source}_first_receipt_utc": first.get(source, {}).get(
                        "received_utc"
                    ),
                    f"{source}_first_request_id": first.get(source, {}).get(
                        "request_id"
                    ),
                    f"{source}_last_mm": latest.get(source, {}).get("mm"),
                    f"{source}_last_state": head["state"] if head else "not_seen",
                    f"{source}_revisions": changed,
                    f"{source}_zero_to_wet": zero_to_wet,
                }
            )
            timeline.extend(
                {
                    "station_id": station,
                    "end_utc": row["end_utc"],
                    "source": source,
                    **e,
                }
                for e in events
            )
        table = first.get("website_table")
        if table:
            prior_detail = next(
                (
                    e
                    for e in reversed(sources.get("website_detail", []))
                    if (e["received_utc"], e["request_id"])
                    <= (table["received_utc"], table["request_id"])
                ),
                None,
            )
            label = "unverified_at_receipt"
            if prior_detail and prior_detail["state"] == "amount":
                label = (
                    "match"
                    if abs(table["mm"] - prior_detail["mm"]) < 1e-6
                    else "different"
                )
            row["first_table_vs_detail"] = label
            comparisons[label] += 1
            if label == "unverified_at_receipt" and "website_detail" in latest:
                equal = abs(table["mm"] - latest["website_detail"]["mm"]) < 1e-6
                comparisons[
                    "later_detail_matches" if equal else "later_detail_differs"
                ] += 1
        else:
            row["first_table_vs_detail"] = "no_numeric_table"
        final_table = latest.get("website_table")
        final_official = latest.get("official_hour")
        if final_table and final_official:
            equal = abs(final_table["mm"] - final_official["mm"]) < 1e-6
            row["last_table_vs_official"] = "match" if equal else "different"
        else:
            row["last_table_vs_official"] = "not_comparable"
        comparisons[f"official:{row['last_table_vs_official']}"] += 1
        rows.append(row)
    return (
        {
            "since_utc": iso(since),
            "last_receipt_utc": iso(last) if last is not None else None,
            "station_hours": len(rows),
            "stations": len({row["station_id"] for row in rows}),
            "poll_outcomes": dict(counts),
            "comparisons": dict(comparisons),
            "first_recorded_numeric_lag_minutes": {
                key: distribution(lags) for key, lags in first_lags.items()
            },
        },
        rows,
        timeline,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("snapshot", "archive", "output"):
        parser.add_argument(f"--{key}", type=Path, required=True)

    def time_arg(value):
        stamp = epoch(value)
        if stamp is None:
            raise argparse.ArgumentTypeError("expected an ISO datetime")
        return stamp

    parser.add_argument("--since", type=time_arg, required=True)
    parser.add_argument("--through", type=time_arg)
    args = parser.parse_args()
    if (
        args.since is None
        or args.since % 3600
        or (args.through is not None and args.through < args.since)
    ):
        parser.error("--since must be a UTC hour boundary before --through")
    report, rows, timeline = replay(
        args.snapshot, args.archive, since=args.since, through=args.through
    )
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "rain-summary.json").write_text(json.dumps(report, indent=2) + "\n")
    if rows:
        with (args.output / "rain-hours.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    with (args.output / "rain-revisions.jsonl").open("w") as f:
        for event in timeline:
            f.write(json.dumps(event) + "\n")


if __name__ == "__main__":
    main()
