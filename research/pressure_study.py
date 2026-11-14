"""Pressure evidence from the fixed November 12 snapshot; no live requests."""

import argparse
import csv
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .audit import read_response
from .moisture_study import FieldStudy, excerpt, field_result
from .wind_study import response_problem

FIELDS = ("p", "ps")


def study(snapshot, archive):
    examples, failures, flags = {}, Counter(), Counter()
    with closing(
        sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        stations = sorted(
            json.loads(
                db.execute(
                    "SELECT definition FROM jobs WHERE id='official_10min'"
                ).fetchone()[0]
            )["station_ids"]
        )
        fields = {
            (station, key): FieldStudy(key, FIELDS)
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
                raise ValueError("Expected definitions from fixed review snapshot")
            parameters = json.loads(read_response(request, archive))
            definitions.append(
                {
                    "request_id": request_id,
                    "url": request["url"],
                    "body_sha256": request["blob_sha256"],
                    "fields": {key: parameters[key] for key in FIELDS},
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
                body = read_response(request, archive)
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
                    examples.setdefault("pilot_row", [excerpt(request, row, FIELDS)])
                for key in FIELDS:
                    if field_result(row, key) == "numeric":
                        if row[key] <= 0:
                            flags[f"{station}:{key}:non_positive"] += 1
                            examples.setdefault(
                                f"{key}:non_positive", [excerpt(request, row, FIELDS)]
                            )
                        other = "p" if key == "ps" else "ps"
                        if field_result(row, other) != "numeric":
                            examples.setdefault(
                                f"{key}:without_{other}",
                                [excerpt(request, row, FIELDS)],
                            )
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
        "quality_flag_poll_counts": dict(flags),
        "parameter_definitions": definitions,
        "method": "Official ten-minute product only; received-poll counts include repeats, not uptime. "
        "Original selected fields; body hashes identify verified archived responses. "
        "No pressure reduction or substitution; p and ps are distinct products.",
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
