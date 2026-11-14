"""Replay the fixed review snapshot for wind evidence; no live calls or HA changes."""

import argparse
import csv
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .audit import distribution, read_response
from .moisture_study import FieldStudy, excerpt, field_result

FIELDS = ("f", "fg", "d")
EXCERPT_FIELDS = (*FIELDS, "d_txt", "dsdev")


def contexts(row):
    """Describe relationships, not corrections or a universal calm threshold."""
    numeric = {key for key in FIELDS if field_result(row, key) == "numeric"}
    flags = []
    for key in ("f", "fg"):
        if key in numeric and row[key] < 0:
            flags.append(f"negative_{key}")
    if "d" in numeric and not 0 <= row["d"] <= 360:
        flags.append("direction_outside_range")
    if {"f", "fg"} <= numeric:
        if row["fg"] < row["f"]:
            flags.append("gust_below_mean")
        if row["f"] == 0 and row["fg"] > 0:
            flags.append("zero_mean_positive_gust")
    if "d" in numeric:
        if "f" not in numeric:
            flags.append("direction_without_mean")
        elif row["f"] == 0:
            flags.append("direction_with_zero_mean")
            if row["d"] != 0:
                flags.append("nonzero_direction_with_zero_mean")
        elif row["f"] > 0 and row["d"] == 0:
            flags.append("zero_direction_positive_mean")
        if row["d"] == 360:
            flags.append("direction_360")
    if "fg" in numeric and "f" not in numeric:
        flags.append("gust_without_mean")
    return flags


def response_problem(request, payload):
    if request["error"]:
        return "transport_error"
    if request["status"] != 200:
        return f"http_{request['status']}"
    if request["provider_status"] is not None:
        return f"provider_{request['provider_status']}"
    if request["truncated"] or request["parser_error"]:
        return "invalid_response"
    if not isinstance(payload, list) or any(
        not isinstance(row, dict) or type(row.get("station")) is not int
        for row in payload
    ):
        return "invalid_response"
    return None


def study(snapshot, archive):
    examples, flags, failures, directions = {}, Counter(), Counter(), Counter()
    zero_direction_text, zero_speed_text = Counter(), Counter()
    zero_direction_speeds = []
    with closing(
        sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        job = json.loads(
            db.execute(
                "SELECT definition FROM jobs WHERE id='official_10min'"
            ).fetchone()[0]
        )
        stations = sorted(job["station_ids"])
        fields = {
            (station, key): FieldStudy(key, EXCERPT_FIELDS)
            for station in stations
            for key in FIELDS
        }
        definitions = []
        for request_id in (108, 109, 110, 111):
            request = db.execute(
                "SELECT r.*,b.path,b.raw_bytes FROM requests r JOIN blobs b ON b.sha256=r.blob_sha256 WHERE r.id=?",
                (request_id,),
            ).fetchone()
            if request is None or "/weather/parameters?" not in request["url"]:
                raise ValueError(
                    "Expected parameter evidence from fixed review snapshot"
                )
            payload = json.loads(read_response(request, archive))
            definitions.append(
                {
                    "request_id": request_id,
                    "url": request["url"],
                    "body_sha256": request["blob_sha256"],
                    "fields": {key: payload[key] for key in (*FIELDS, "dsdev")},
                }
            )
        polls = 0
        for request in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r LEFT JOIN blobs b ON b.sha256=r.blob_sha256 "
            "WHERE job_id='official_10min' ORDER BY finished,id"
        ):
            polls += 1
            payload = None
            if request["blob_sha256"] and not request["truncated"]:
                body = read_response(request, archive)  # Fail on corrupt archive bytes.
                try:
                    payload = json.loads(body)
                except (ValueError, UnicodeError):
                    pass
            problem = response_problem(request, payload)
            if problem:
                failures[problem] += 1
                for item in fields.values():
                    item.counts["failed_response"] += 1
                continue
            for station in stations:
                rows = [row for row in payload if row["station"] == station]
                if len(rows) != 1:
                    for key in FIELDS:
                        fields[station, key].counts[
                            "omitted" if not rows else "duplicate_station"
                        ] += 1
                    continue
                row = rows[0]
                if station == 1474:
                    examples.setdefault(
                        "pilot_row", [excerpt(request, row, EXCERPT_FIELDS)]
                    )
                for flag in contexts(row):
                    flags[f"{station}:{flag}"] += 1
                    examples.setdefault(flag, [excerpt(request, row, EXCERPT_FIELDS)])
                    if station == 1474:
                        examples.setdefault(
                            f"pilot:{flag}", [excerpt(request, row, EXCERPT_FIELDS)]
                        )
                text = json.dumps(row.get("d_txt"), ensure_ascii=False, sort_keys=True)
                directions[text] += 1
                if field_result(row, "d") == "numeric" and row["d"] == 0:
                    zero_direction_text[text] += 1
                    if field_result(row, "f") == "numeric":
                        zero_direction_speeds.append(row["f"])
                        previous = examples.get("maximum_speed_at_zero_direction")
                        if previous is None or row["f"] > previous[0]["row"]["f"]:
                            examples["maximum_speed_at_zero_direction"] = [
                                excerpt(request, row, EXCERPT_FIELDS)
                            ]
                if field_result(row, "f") == "numeric" and row["f"] == 0:
                    zero_speed_text[text] += 1
                for key in FIELDS:
                    event = fields[station, key].add(row, request)
                    if event:
                        name, before, after = event
                        examples.setdefault(f"{key}:{name}", [before, after])
        cutoff = db.execute("SELECT MAX(finished) FROM requests").fetchone()[0]
    return [item.summary(station) for (station, _), item in fields.items()], {
        "cutoff_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "polls": polls,
        "station_ids": stations,
        "failures": dict(failures),
        "context_poll_counts": dict(sorted(flags.items())),
        "direction_text_poll_counts": dict(sorted(directions.items())),
        "text_when_direction_zero": dict(sorted(zero_direction_text.items())),
        "text_when_speed_zero": dict(sorted(zero_speed_text.items())),
        "speed_when_direction_zero": distribution(zero_direction_speeds),
        "parameter_definitions": definitions,
        "method": "Official ten-minute product only. Poll counts include repeats; not uptime or independent measurements. "
        "Timestamp gaps are not publication guarantees. Context flags describe relationships, not corrections. "
        "Selected original fields retained; hashes refer to full archived bodies. Naive timestamps interpreted as UTC.",
        "examples": examples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--examples", type=Path, required=True)
    args = parser.parse_args()
    rows, evidence = study(args.snapshot, args.archive)
    with args.output.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    args.examples.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
