"""Replay all sampled official stations; characterize evidence, not eligibility."""

import argparse
import csv
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from custom_components.vedur_is.temperature import (
    FIELDS,
    FUTURE_TOLERANCE_SECONDS,
    InvalidResponse,
    MeasurementState,
    parse_observations,
)

from .audit import distribution, read_response
from .moisture_study import excerpt
from .wind_study import response_problem


class FieldReplay:
    """One field's receipt-order history, independent of other stations/fields."""

    def __init__(self):
        self.state = MeasurementState()
        self.results = Counter()
        self.statuses = Counter()
        self.flags = Counter()
        self.transitions = Counter()
        self.history = {}
        self.seen_values = set()
        self.first_value_lags = {}
        self.accepted_times = set()
        self.accepted_ages = []

    def step(self, reading, problem, request):
        now = request["finished"]
        event = None
        if problem:
            self.results[problem] += 1
            self.state.fail(problem)
        else:
            self.results[reading.result] += 1
            self.flags.update(reading.quality_flags)
            if reading.time is not None:
                signature = (reading.result, reading.value, reading.raw_value)
                previous = self.history.get(reading.time)
                if previous is not None and previous[0] != signature:
                    old = previous[0][0]
                    kind = (
                        "value_revision"
                        if old == reading.result == "value"
                        else f"{old}_to_{reading.result}"
                    )
                    self.transitions[kind] += 1
                    event = (kind, previous[1])
                self.history[reading.time] = (signature, request["id"])
                if reading.result == "value":
                    self.seen_values.add((reading.time, reading.value))
                    age = (now - reading.time.timestamp()) / 60
                    self.first_value_lags.setdefault(reading.time, age)
            self.state.accept(reading, now, now)
            if self.state.latest_result in {"future_time", "out_of_order"}:
                self.results[self.state.latest_result] += 1
            if reading.result == self.state.latest_result == "value":
                self.accepted_times.add(reading.time.timestamp())
                self.accepted_ages.append((now - reading.time.timestamp()) / 60)

        status = self.state.status(now, now)
        self.statuses[status] += 1
        if status in {"current", "retained"}:
            sample = self.state.sample
            if (sample.time, sample.value) not in self.seen_values:
                raise AssertionError("Visible sample lacks same-field lineage")
            if (
                sample.time.timestamp() > now + FUTURE_TOLERANCE_SECONDS
                or now >= sample.expires_at
                or now >= sample.expiry_deadline
            ):
                raise AssertionError("Visible sample violates freshness contract")
        return event

    def summary(self):
        gaps = [(b - a) / 60 for a, b in pairwise(sorted(self.accepted_times))]
        return {
            "parser_and_time_results": dict(sorted(self.results.items())),
            "display_status_poll_counts": dict(sorted(self.statuses.items())),
            "quality_flags": dict(sorted(self.flags.items())),
            "same_time_transitions": dict(sorted(self.transitions.items())),
            "distinct_accepted_times": len(self.accepted_times),
            "source_step_minutes": dict(sorted(Counter(gaps).items())),
            "source_step_distribution_minutes": distribution(gaps),
            "first_value_receipt_lag_minutes": distribution(
                self.first_value_lags.values()
            ),
            "accepted_value_poll_age_minutes": distribution(self.accepted_ages),
        }


def captured_request(db, request_id):
    return db.execute(
        "SELECT r.*,b.path,b.raw_bytes FROM requests r "
        "LEFT JOIN blobs b ON b.sha256=r.blob_sha256 WHERE r.id=?",
        (request_id,),
    ).fetchone()


def replay(snapshot, archive, metadata_path):
    metadata = {row["station_id"]: row for row in json.loads(metadata_path.read_text())}
    examples, failures, receipts = {}, Counter(), []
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
            (station, field): FieldReplay() for station in stations for field in FIELDS
        }
        for request in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r "
            "LEFT JOIN blobs b ON b.sha256=r.blob_sha256 "
            "WHERE job_id='official_10min' ORDER BY finished,id"
        ):
            receipts.append(request["finished"])
            payload = None
            if request["blob_sha256"]:
                body = read_response(request, archive)  # Corruption aborts the study.
                try:
                    payload = json.loads(body)
                except (ValueError, UnicodeError):
                    pass
            problem = response_problem(request, payload)
            if problem:
                failures[problem] += 1
            for station in stations:
                station_problem = problem
                readings = {}
                if not problem:
                    try:
                        readings = parse_observations(payload, station)
                    except InvalidResponse as err:
                        station_problem = str(err)
                for field, api_key in FIELDS.items():
                    reading = readings.get(field)
                    if reading is not None and reading.result == "value":
                        row = next(r for r in payload if r["station"] == station)
                        if reading.value != row[api_key]:
                            raise AssertionError("Parser changed upstream number")
                    replay_field = fields[station, field]
                    event = replay_field.step(reading, station_problem, request)
                    if station_problem:
                        continue
                    interesting = list(reading.quality_flags)
                    if event:
                        interesting.append(event[0])
                    if replay_field.state.latest_result in {
                        "future_time",
                        "out_of_order",
                    }:
                        interesting.append(replay_field.state.latest_result)
                    # Keep one original-row example per field/reason, with both
                    # receipts for revisions; no fabricated timestamps or values.
                    for reason in interesting:
                        key = f"{field}:{reason}"
                        if key in examples:
                            continue
                        request_ids = (
                            [event[1], request["id"]]
                            if event and reason == event[0]
                            else [request["id"]]
                        )
                        cases = []
                        for request_id in request_ids:
                            source = captured_request(db, request_id)
                            rows = json.loads(read_response(source, archive))
                            row = next(r for r in rows if r["station"] == station)
                            cases.append(
                                excerpt(source, row, (*FIELDS.values(), "d_txt"))
                            )
                        examples[key] = cases
        cutoff = db.execute("SELECT MAX(finished) FROM requests").fetchone()[0]
    report = {
        "snapshot_cutoff_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "first_poll_utc": datetime.fromtimestamp(receipts[0], UTC).isoformat(),
        "last_poll_utc": datetime.fromtimestamp(receipts[-1], UTC).isoformat(),
        "polls": len(receipts),
        "job": job,
        "response_failures": dict(failures),
        "receipt_step_minutes": distribution(
            [(b - a) / 60 for a, b in pairwise(receipts)]
        ),
        "method": (
            "Actual parser and field state, ordered by receipt; same-field raw-number "
            "lineage and 20/30-minute freshness asserted. Counts are polls, not uptime. "
            "Result counts also include timestamp rejection, so are not disjoint. "
            "Source steps are between accepted timestamps seen by this collector, "
            "not guaranteed instrument cadence. First-value lag is first captured "
            "numeric availability, not publication time. Batch parameters=all evidence "
            "does not establish individual parameters=basic parity for new stations. "
            "Metadata is campaign-selection metadata, not a live capability promise."
        ),
        "stations": [
            {
                "station_id": station,
                "name": metadata[station]["name"],
                "owner": metadata[station]["owner"],
                "type": metadata[station]["type"],
                "fields": {field: fields[station, field].summary() for field in FIELDS},
            }
            for station in stations
        ],
    }
    return report, examples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, default=Path("research/stations.json"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--examples", type=Path, required=True)
    parser.add_argument("--csv", type=Path, required=True)
    args = parser.parse_args()
    report, examples = replay(args.snapshot, args.archive, args.metadata)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    args.examples.write_text(json.dumps(examples, indent=2, ensure_ascii=False) + "\n")
    with args.csv.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            [
                "station",
                "name",
                "owner",
                "field",
                "distinct_times",
                "median_step_min",
                "max_step_min",
                "first_value_lag_p95_min",
                "current_polls",
                "retained_polls",
                "stale_polls",
                "missing_polls",
                "quality_rejected_polls",
                "error_polls",
            ]
        )
        for station in report["stations"]:
            for field, data in station["fields"].items():
                steps = data["source_step_distribution_minutes"]
                statuses = data["display_status_poll_counts"]
                writer.writerow(
                    [
                        station["station_id"],
                        station["name"],
                        station["owner"],
                        field,
                        data["distinct_accepted_times"],
                        steps.get("median"),
                        steps.get("max"),
                        data["first_value_receipt_lag_minutes"].get("p95"),
                        *(
                            statuses.get(key, 0)
                            for key in (
                                "current",
                                "retained",
                                "stale",
                                "missing",
                                "quality_rejected",
                                "error",
                            )
                        ),
                    ]
                )


if __name__ == "__main__":
    main()
