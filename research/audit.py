"""Independent, chronological evidence audit. No HA or live network access."""

import argparse
import gzip
import hashlib
import itertools
import json
import math
import sqlite3
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

from .collector import parse_body


def utc_time(value):
    """Retain the campaign's explicit, provisional UTC assumption for naive dates."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


def finite_number(value):
    """Accept XML numeric text, but never interpret missingness or booleans as zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def distribution(values):
    values = sorted(values)
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "min": values[0],
        "median": median(values),
        "p95": values[math.ceil(len(values) * 0.95) - 1],
        "max": values[-1],
    }


def verified_body(archive, path, digest, size):
    """Verify archived wire bytes before interpreting HTTP content encoding."""
    raw = gzip.decompress((archive / path).read_bytes())
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Archive checksum/size mismatch: {path}")
    return raw


def read_response(row, archive):
    wire = verified_body(archive, row["path"], row["blob_sha256"], row["raw_bytes"])
    return parse_body(
        {"body": wire, "headers": json.loads(row["headers"] or "{}")},
        16 * 1024 * 1024,
    )


def temperature_records(kind, body):
    """Yield source-specific rows without combining products or filling fields."""
    if kind == "xml_obs":
        root = ET.fromstring(body)
        if root.tag != "observations":
            raise ValueError("Expected observations XML")
        for station in root.findall("station"):
            yield (
                station.attrib["id"],
                station.findtext("time"),
                station.findtext("T"),
                station.get("valid") == "1" and not station.findtext("err"),
            )
        return
    payload = json.loads(body)
    if (
        isinstance(payload, dict)
        and type(payload.get("status")) is int
        and payload["status"] >= 400
    ):
        raise ValueError(f"Provider error {payload['status']}")
    if kind == "official_observation":
        if not isinstance(payload, list):
            raise ValueError("Expected official observation list")
        for row in payload:
            yield str(row["station"]), row.get("time"), row.get("t"), True
    elif kind == "gott_observation":
        yield (
            str(payload["station"]),
            payload.get("observationTime"),
            payload.get("temperature"),
            True,
        )
    else:
        raise ValueError(f"Unsupported audit product: {kind}")


@dataclass
class TemperatureTimeline:
    """Replay polls in receipt order; do not collapse repeated response bodies."""

    counts: Counter = field(default_factory=Counter)
    timestamps: set = field(default_factory=set)
    numeric_times: set = field(default_factory=set)
    previous_values: dict = field(default_factory=dict)
    arrivals: list = field(default_factory=list)
    ages: list = field(default_factory=list)
    visibility_brackets: list = field(default_factory=list)
    first_poll: float | None = None
    previous_start: float | None = None
    previous_finish: float | None = None
    latest: dict | None = None
    examples: dict = field(default_factory=dict)

    def add(self, *, started, finished, request, raw_time, value, valid):
        if self.previous_finish is not None and finished < self.previous_finish:
            raise ValueError("Replay must be ordered by receipt time")
        self.previous_finish = finished
        self.counts["returned_rows"] += 1
        if self.first_poll is None:
            self.first_poll = finished
        stamp = utc_time(raw_time)
        number = finite_number(value)
        if not valid or stamp is None:
            self.counts["invalid_provider_record_or_time"] += 1
            self.examples.setdefault("invalid_provider_record_or_time", request)
            return
        stamp = stamp.timestamp()
        self.timestamps.add(stamp)
        if stamp > finished:
            self.counts["future_record_timestamp"] += 1
            self.examples.setdefault("future_record_timestamp", request)
        if stamp in self.previous_values and self.previous_values[stamp] != number:
            self.counts["temperature_changes_same_timestamp"] += 1
            self.examples.setdefault("temperature_changes_same_timestamp", request)
            if self.previous_values[stamp] is None and number is not None:
                self.counts["temperature_arrives_after_record"] += 1
                self.examples.setdefault("temperature_arrives_after_record", request)
        self.previous_values[stamp] = number
        self.latest = {"request": request, "raw_time": raw_time, "temperature": number}
        if number is None:
            self.counts["no_numeric_temperature"] += 1
        else:
            self.counts["numeric_temperature"] += 1
            age = (finished - stamp) / 60
            self.ages.append(age)
            if age < 0:
                self.counts["future_temperature_timestamp"] += 1
                self.examples.setdefault("future_temperature_timestamp", request)
            if stamp not in self.numeric_times:
                self.numeric_times.add(stamp)
                # A value already present on the first poll is left-censored.
                if finished != self.first_poll:
                    self.arrivals.append(age)
                    if self.previous_start is not None:
                        self.visibility_brackets.append(
                            (finished - self.previous_start) / 60
                        )
        self.previous_start = started

    def result(self):
        stamps = sorted(self.timestamps)
        return {
            **self.counts,
            "distinct_record_times": len(stamps),
            "distinct_numeric_temperature_times": len(self.numeric_times),
            "record_step_minutes": dict(
                Counter((b - a) / 60 for a, b in itertools.pairwise(stamps))
            ),
            "first_numeric_seen_age_minutes": distribution(self.arrivals),
            "poll_temperature_age_minutes": distribution(self.ages),
            # Sensitivity scenarios, not approved sensor expiry policies or uptime.
            "numeric_polls_within_age_minutes": {
                str(limit): sum(0 <= age <= limit for age in self.ages)
                for limit in (15, 30, 60, 90)
            },
            "numeric_first_seen_bracket_minutes": distribution(
                self.visibility_brackets
            ),
            "latest_returned": self.latest,
            "example_requests": self.examples,
        }


def audit(snapshot, archive):
    """Check every blob, then independently replay candidate temperature products."""
    with sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        jobs = {
            row["id"]: json.loads(row["definition"])
            for row in db.execute("SELECT id,definition FROM jobs")
        }
        integrity = db.execute("PRAGMA quick_check").fetchone()[0]
        verified = 0
        for blob in db.execute("SELECT * FROM blobs"):
            verified_body(archive, blob["path"], blob["sha256"], blob["raw_bytes"])
            verified += 1
        timelines = defaultdict(TemperatureTimeline)
        failures = []
        outcomes = Counter()
        previous = {}
        gaps = defaultdict(list)
        responses = Counter()
        attempts = Counter()
        row_counts = Counter()
        # Cache only the last body for each job. A -> B -> A remains three events.
        cache = {}
        for row in db.execute(
            """SELECT r.*,b.path,b.raw_bytes FROM requests r
            LEFT JOIN blobs b ON b.sha256=r.blob_sha256
            ORDER BY r.finished, r.id"""
        ):
            job = jobs[row["job_id"]]
            if row["finished"] is None:
                outcomes["in_flight"] += 1
                continue
            if row["job_id"] in previous:
                gaps[row["job_id"]].append(
                    (row["started"] - previous[row["job_id"]]) / 60
                )
            previous[row["job_id"]] = row["started"]
            outcome = (
                "transport_error"
                if row["error"]
                else f"HTTP_{row['status']}_provider_{row['provider_status']}"
            )
            outcomes[outcome] += 1
            if job["kind"] not in {
                "official_observation",
                "gott_observation",
                "xml_obs",
            }:
                continue
            product = "gott_latest" if job["kind"] == "gott_observation" else job["id"]
            for sid in job["station_ids"]:
                attempts[(product, str(sid))] += 1
            if row["status"] != 200 or row["error"] or row["truncated"]:
                continue
            try:
                signature = (row["blob_sha256"], row["headers"])
                cached = cache.get(job["id"])
                if cached is None or cached[0] != signature:
                    records = list(
                        temperature_records(job["kind"], read_response(row, archive))
                    )
                    cache[job["id"]] = (signature, records)
                else:
                    records = cached[1]
                for sid in job["station_ids"]:
                    responses[(product, str(sid))] += 1
                for sid, raw_time, temperature, valid in records:
                    row_counts[(product, sid)] += 1
                    timelines[(product, sid)].add(
                        started=row["started"],
                        finished=row["finished"],
                        request=row["id"],
                        raw_time=raw_time,
                        value=temperature,
                        valid=valid,
                    )
            except (ValueError, KeyError, TypeError, ET.ParseError) as error:
                failures.append({"request": row["id"], "reason": str(error)})
        stations = [
            {
                "product": product,
                "station": sid,
                "request_attempts": attempts[(product, sid)],
                "successful_response_opportunities": responses[(product, sid)],
                "omitted_rows": responses[(product, sid)] - row_counts[(product, sid)],
                **timelines[(product, sid)].result(),
            }
            for product, sid in sorted(attempts)
        ]
        return {
            "snapshot": str(snapshot.resolve()),
            "requests": db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],
            "last_request": db.execute("SELECT MAX(id) FROM requests").fetchone()[0],
            "cutoff_utc": datetime.fromtimestamp(
                db.execute("SELECT MAX(finished) FROM requests").fetchone()[0],
                UTC,
            ).isoformat(),
            "database_integrity": integrity,
            "verified_blobs": verified,
            "outcomes": dict(outcomes),
            "response_rejections": dict(Counter(x["reason"] for x in failures)),
            "rejection_examples": failures[:20],
            "job_poll_gap_minutes": {k: distribution(v) for k, v in gaps.items()},
            "temperature_profiles": stations,
            "method": (
                "Raw bodies hash/size checked. Replay every receipt; no deduplication "
                "of time or outcomes. XML valid=1 and no error required. Numeric "
                "temperature excludes missing/nonfinite/bool but applies no range or "
                "expiry rule. Naive timestamps provisionally UTC. First-seen ages "
                "exclude values on each station/product's first poll. Brackets use "
                "the preceding valid row request start and current receipt, not exact "
                "publication times. No availability inference from omitted rows."
            ),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.snapshot, args.archive)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(
        json.dumps(
            {
                k: v
                for k, v in result.items()
                if k
                not in {
                    "temperature_profiles",
                    "job_poll_gap_minutes",
                    "rejection_examples",
                }
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
