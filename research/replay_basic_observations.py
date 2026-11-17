"""Replay four admitted stations through the actual parser/model at receipt time."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from custom_components.vedur_is.temperature import (
    FIELDS,
    MeasurementState,
    parse_observations,
)

from .audit import read_response
from .moisture_study import excerpt
from .wind_study import response_problem

CASE_REQUESTS = {1, 1202, 1242, 10118, 10215, 71966, 125682}
# Preserve this historical study's scope when runtime admission expands.
REVIEWED_STATIONS = (1474, 31475, 3470, 3229)


def replay(snapshot, archive):
    states = {
        (station, field): MeasurementState()
        for station in REVIEWED_STATIONS
        for field in FIELDS
    }
    counts = {key: Counter() for key in states}
    seen = {key: set() for key in states}
    examples = []
    polls = 0
    with closing(
        sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        metadata = db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r JOIN blobs b ON b.sha256=r.blob_sha256 WHERE r.id=106"
        ).fetchone()
        station_rows = [
            row
            for row in json.loads(read_response(metadata, archive))
            if row["station"] in REVIEWED_STATIONS
        ]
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
            now = request["finished"]
            for station in REVIEWED_STATIONS:
                readings = parse_observations(payload, station) if not problem else {}
                if request["id"] in CASE_REQUESTS and not problem:
                    examples.extend(
                        excerpt(request, row, (*FIELDS.values(), "d_txt"))
                        for row in payload
                        if row["station"] == station
                    )
                for field in FIELDS:
                    key = (station, field)
                    state = states[key]
                    if problem:
                        state.fail(problem)
                    else:
                        reading = readings[field]
                        if reading.result == "value":
                            # Independent lineage check: no calculation or source filling.
                            row = next(
                                row for row in payload if row["station"] == station
                            )
                            if reading.value != row[FIELDS[field]]:
                                raise AssertionError("Parser changed upstream number")
                            seen[key].add((reading.time, reading.value))
                        state.accept(reading, now, now)
                    status = state.status(now, now)
                    counts[key][status] += 1
                    if status in {"current", "retained"}:
                        sample = state.sample
                        if (sample.time, sample.value) not in seen[key]:
                            raise AssertionError(
                                "Displayed sample lacks same-field source lineage"
                            )
                        if (
                            sample.time.timestamp() > now + 120
                            or now >= sample.expires_at
                        ):
                            raise AssertionError(
                                "Displayed sample violates time contract"
                            )
        cutoff = db.execute("SELECT MAX(finished) FROM requests").fetchone()[0]
    return {
        "cutoff_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "polls": polls,
        "stations": list(REVIEWED_STATIONS),
        "method": "Actual observation parser and per-field state, archived receipt-time replay. "
        "20-minute current / 30-minute expiry; no rescheduled requests or simulated HA timer. "
        "Counts include repeated polls, not time-weighted availability. Same-field lineage and age asserted. "
        "Separate runtime tests exercise timers, HTTP and HA presentation.",
        "field_status_poll_counts": {
            f"{station}:{field}": dict(sorted(count.items()))
            for (station, field), count in counts.items()
        },
    }, {
        "metadata": {
            "request_id": metadata["id"],
            "url": metadata["url"],
            "body_sha256": metadata["blob_sha256"],
            "rows": station_rows,
        },
        "examples": examples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--examples", type=Path, required=True)
    args = parser.parse_args()
    report, examples = replay(args.snapshot, args.archive)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    args.examples.write_text(json.dumps(examples, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
