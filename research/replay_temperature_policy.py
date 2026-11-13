"""Replay archived official polls through the milestone-4 policy sketch."""

import argparse
import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from .audit import read_response, utc_time
from .temperature_policy import MISSING, TemperaturePolicy

STATIONS = (1470, 1474, 31475, 3470, 2862, 6975, 2693)


def deliver(policy, payload, station, now):
    if not isinstance(payload, list) or any(not isinstance(r, dict) for r in payload):
        return policy.receive(now, problem="invalid_response")
    rows = [
        r for r in payload if type(r.get("station")) is int and r["station"] == station
    ]
    if len(rows) != 1:
        return policy.receive(
            now, problem="omitted" if not rows else "duplicate_station"
        )
    row = rows[0]
    stamp = utc_time(row.get("time"))
    return policy.receive(
        now, stamp.timestamp() if stamp else None, row.get("t", MISSING)
    )


def replay(
    snapshot, archive, *, policy_factory=TemperaturePolicy, deliver_reading=deliver
):
    policies = {station: policy_factory() for station in STATIONS}
    counts = {station: Counter() for station in STATIONS}
    reasons = {station: Counter() for station in STATIONS}
    with sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        job = db.execute(
            "SELECT definition FROM jobs WHERE id='official_10min'"
        ).fetchone()
        if job is None or not set(STATIONS).issubset(json.loads(job[0])["station_ids"]):
            raise ValueError("Replay stations must all be included in the archived job")
        request_count, last_id, cutoff = db.execute(
            "SELECT COUNT(*), MAX(id), MAX(finished) FROM requests"
        ).fetchone()
        for row in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r "
            "LEFT JOIN blobs b ON b.sha256=r.blob_sha256 "
            "WHERE job_id='official_10min' ORDER BY finished,id"
        ):
            problem = None
            payload = None
            if row["error"]:
                problem = "transport_error"
            elif row["status"] != 200:
                problem = f"http_{row['status']}"
            elif row["provider_status"] is not None:
                problem = f"provider_{row['provider_status']}"
            elif row["truncated"] or row["parser_error"]:
                problem = "invalid_response"
            else:
                # Integrity failures abort the study; do not count them as API errors.
                body = read_response(row, archive)
                try:
                    payload = json.loads(body)
                except (ValueError, UnicodeError):
                    problem = "invalid_response"
            for station, policy in policies.items():
                result = (
                    policy.receive(row["finished"], problem=problem)
                    if problem
                    else deliver_reading(policy, payload, station, row["finished"])
                )
                counts[station][result.status] += 1
                if result.status == "retained":
                    reasons[station][
                        "overdue"
                        if result.latest_result == "value"
                        else result.latest_result
                    ] += 1
    return {
        "snapshot_requests": request_count,
        "snapshot_last_request": last_id,
        "cutoff_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "method": "Poll-time replay, not time-weighted uptime. Official ten-minute temperature only. "
        "Current below 20 minutes, retained below 30, expired at 30. "
        "Slower stations are comparison cases, not approved for these limits. "
        "No new polling or production changes. No HA runtime/timer validation.",
        "stations": [
            {
                "station_id": station,
                "attempts": sum(counts[station].values()),
                "states": dict(sorted(counts[station].items())),
                "retained_reasons": dict(sorted(reasons[station].items())),
            }
            for station in STATIONS
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = replay(args.snapshot, args.archive)
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
