"""Bounded humidity/dew-point evidence study; no live requests or HA policy."""

import argparse
import csv
import json
import math
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from .audit import distribution, read_response, utc_time

FIELDS = ("t", "rh", "td")


def field_result(row, key):
    if key not in row:
        return "absent"
    value = row[key]
    if value is None:
        return "null"
    try:
        valid = type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        valid = False
    return "numeric" if valid else "invalid"


def quality_flags(row):
    flags = []
    if field_result(row, "rh") == "numeric" and not 0 <= row["rh"] <= 100:
        flags.append("humidity_outside_nominal_range")
    if (
        all(field_result(row, key) == "numeric" for key in ("t", "td"))
        and row["td"] > row["t"]
    ):
        flags.append("dew_point_above_temperature")
    return flags


def excerpt(request, row, fields=FIELDS):
    return {
        "request_id": request["id"],
        "url": request["url"],
        "received_utc": datetime.fromtimestamp(request["finished"], UTC).isoformat(),
        "body_sha256": request["blob_sha256"],
        "row": {key: row[key] for key in ("station", "time", *fields) if key in row},
    }


class FieldStudy:
    def __init__(self, key, fields=FIELDS):
        self.key = key
        self.fields = fields
        self.counts = Counter()
        self.transitions = Counter()
        self.values = []
        self.ages = []
        self.numeric_times = set()
        self.previous = {}

    def add(self, row, request):
        raw_time = row.get("time")
        stamp = utc_time(raw_time)
        if stamp is None or len(raw_time) < 19 or raw_time[10] != "T":
            self.counts["invalid_time"] += 1
            return None
        result = field_result(row, self.key)
        self.counts[result] += 1
        old = self.previous.get(stamp)
        event = None
        if old is not None:
            old_row = old["row"]
            old_result = field_result(old_row, self.key)
            if old_result != result:
                event = f"{old_result}_to_{result}"
            elif result == "numeric" and old_row[self.key] != row[self.key]:
                event = "numeric_revision"
            if event:
                self.transitions[event] += 1
        current = excerpt(request, row, self.fields)
        self.previous[stamp] = current
        if result == "numeric":
            self.values.append(row[self.key])
            self.ages.append((request["finished"] - stamp.timestamp()) / 60)
            self.numeric_times.add(stamp.timestamp())
        return (event, old, current) if event else None

    def summary(self, station):
        ages = distribution(self.ages)
        times = sorted(self.numeric_times)
        gaps = distribution([(b - a) / 60 for a, b in pairwise(times)])
        return {
            "station": station,
            "field": self.key,
            "attempts": sum(self.counts.values()),
            **{
                key: self.counts[key]
                for key in (
                    "numeric",
                    "null",
                    "absent",
                    "invalid",
                    "invalid_time",
                    "omitted",
                    "duplicate_station",
                    "failed_response",
                )
            },
            "min": min(self.values, default=None),
            "max": max(self.values, default=None),
            "age_min_minutes": ages.get("min"),
            "age_p95_minutes": ages.get("p95"),
            "age_max_minutes": ages.get("max"),
            "future_polls": sum(age < 0 for age in self.ages),
            "age_ge_30min_polls": sum(age >= 30 for age in self.ages),
            "distinct_numeric_times": len(times),
            "gap_median_minutes": gaps.get("median"),
            "gap_max_minutes": gaps.get("max"),
            "same_time_transitions": json.dumps(dict(sorted(self.transitions.items()))),
        }


def study(snapshot, archive):
    examples, flags, failures = {}, Counter(), Counter()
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
            (station, key): FieldStudy(key) for station in stations for key in FIELDS
        }
        definition = db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r "
            "JOIN blobs b ON b.sha256=r.blob_sha256 WHERE r.id=108"
        ).fetchone()
        if definition is None or "/weather/parameters?" not in definition["url"]:
            raise ValueError(
                "Expected parameter evidence from the fixed review snapshot"
            )
        parameters = json.loads(read_response(definition, archive))
        parameter_evidence = {
            "request_id": definition["id"],
            "url": definition["url"],
            "body_sha256": definition["blob_sha256"],
            "fields": {key: parameters[key] for key in FIELDS},
        }
        polls = 0
        for request in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r "
            "LEFT JOIN blobs b ON b.sha256=r.blob_sha256 "
            "WHERE job_id='official_10min' ORDER BY finished,id"
        ):
            polls += 1
            problem, payload = None, None
            if request["error"]:
                problem = "transport_error"
            elif request["status"] != 200:
                problem = f"http_{request['status']}"
            elif request["provider_status"] is not None:
                problem = f"provider_{request['provider_status']}"
            elif request["truncated"] or request["parser_error"]:
                problem = "invalid_response"
            else:
                body = read_response(request, archive)  # Integrity failure aborts.
                try:
                    payload = json.loads(body)
                except (ValueError, UnicodeError):
                    problem = "invalid_response"
                if not isinstance(payload, list) or any(
                    not isinstance(row, dict) or type(row.get("station")) is not int
                    for row in payload
                ):
                    problem = "invalid_response"
            if problem:
                failures[problem] += 1
                for item in fields.values():
                    item.counts["failed_response"] += 1
                continue
            for station in stations:
                rows = [row for row in payload if row["station"] == station]
                if len(rows) != 1:
                    reason = "omitted" if not rows else "duplicate_station"
                    for key in FIELDS:
                        fields[station, key].counts[reason] += 1
                    continue
                row = rows[0]
                for flag in quality_flags(row):
                    flags[f"{station}:{flag}"] += 1
                    examples.setdefault(flag, [excerpt(request, row)])
                    if station == 31475:
                        examples.setdefault(
                            "kauptun_quality_flag", [excerpt(request, row)]
                        )
                if station == 1474:
                    examples.setdefault("pilot_row", [excerpt(request, row)])
                for key in FIELDS:
                    event = fields[station, key].add(row, request)
                    if event and key != "t":
                        name, before, after = event
                        examples.setdefault(f"{key}:{name}", [before, after])
        cutoff = db.execute("SELECT MAX(finished) FROM requests").fetchone()[0]
    return [item.summary(station) for (station, _), item in fields.items()], {
        "cutoff_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "polls": polls,
        "station_ids": stations,
        "failures": dict(failures),
        "quality_flag_poll_counts": dict(sorted(flags.items())),
        "parameter_definitions": parameter_evidence,
        "method": "Official ten-minute product only. Counts and ages are per received poll, "
        "not uptime; gaps are between observed numeric timestamps, not publication guarantees. "
        "Transitions compare successive occurrences of the same station/field/timestamp. "
        "Excerpts retain exact selected fields; hashes identify full archived bodies. "
        "Quality flags describe suspect relationships, not proof of faulty instruments.",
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
