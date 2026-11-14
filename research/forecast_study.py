"""Audit archived Gottvedur chart forecasts without inventing forecast intervals."""

import argparse
import json
import math
import sqlite3
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from .audit import distribution, read_response

SERIES = ("today", "nextDays")
FIELDS = (
    "temperature",
    "windSpeed",
    "windDirection",
    "precipitation",
    "humidity",
    "pressure",
    "dewPoint",
    "precipitationProbability",
)


def timestamp(value):
    """Interpret naive source times as UTC, but reject date-only strings."""
    if not isinstance(value, str) or "T" not in value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (
        parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    )


def value_kind(row, field):
    if field not in row:
        return "absent"
    value = row[field]
    if value is None:
        return "null"
    if type(value) not in (int, float):
        return "invalid"
    try:
        return "numeric" if math.isfinite(value) else "invalid"
    except OverflowError:
        return "invalid"


def inspect_chart(payload):
    """Report conflicts instead of silently choosing a series/model or sorting rows."""
    if not isinstance(payload, dict):
        raise TypeError("chart_not_object")
    if type(payload.get("status")) is int and payload["status"] >= 400:
        raise ValueError(f"provider_{payload['status']}")
    points, issues = {}, Counter()
    for name in SERIES:
        rows = payload.get(name)
        if not isinstance(rows, list):
            raise TypeError(f"{name}_not_list")
        seen, previous = {}, None
        for row in rows:
            if not isinstance(row, dict):
                issues["invalid_row"] += 1
                continue
            stamp = timestamp(row.get("time"))
            if stamp is None:
                issues["invalid_time"] += 1
                continue
            if previous is not None and stamp < previous:
                issues["unordered_rows"] += 1
            previous = stamp
            if stamp in seen:
                issues[
                    "duplicate_time" if row == seen[stamp] else "conflicting_time"
                ] += 1
            else:
                seen[stamp] = row
            if not isinstance(row.get("model"), str) or not row["model"]:
                issues["missing_model"] += 1
        for stamp, row in seen.items():
            if stamp in points:
                issues[
                    "identical_overlap"
                    if row == points[stamp]
                    else "conflicting_overlap"
                ] += 1
            else:
                points[stamp] = row
    # This union is ONLY an audit aid. Conflicting rows must not reach a runtime
    # merger using its incidental first-series precedence.
    return points, issues


def provenance(request):
    return {
        "request_id": request["id"],
        "url": request["url"],
        "received_utc": datetime.fromtimestamp(request["finished"], UTC).isoformat(),
        "body_sha256": request["blob_sha256"],
    }


def excerpt(request, station, payload, selections):
    return {
        **provenance(request),
        "requested_station_id": station,
        "envelope_keys": sorted(payload),
        "series_lengths": {name: len(payload[name]) for name in SERIES},
        "rows": selections,
    }


def study(snapshot, archive):
    counts, envelope_keys, row_keys, icons, models = (Counter() for _ in range(5))
    stations, fields = defaultdict(Counter), defaultdict(Counter)
    steps, model_steps = Counter(), Counter()
    examples, seen, previous = {}, set(), {}
    lead_start, lead_end, change_gaps = [], [], []
    previous_change, last_digest, last_outcome = {}, {}, {}
    with closing(
        sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        jobs = {
            row["id"]: json.loads(row["definition"])
            for row in db.execute("SELECT * FROM jobs")
            if json.loads(row["definition"])["kind"] == "gott_forecast"
        }
        for request in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r LEFT JOIN blobs b "
            "ON b.sha256=r.blob_sha256 ORDER BY finished,r.id"
        ):
            if request["job_id"] not in jobs:
                continue
            station = jobs[request["job_id"]]["station_ids"][0]
            stats = stations[station]
            counts["polls"] += 1
            stats["polls"] += 1
            if (
                request["error"]
                or request["status"] != 200
                or request["truncated"]
                or not request["blob_sha256"]
            ):
                key = (
                    "transport_failure"
                    if request["error"]
                    else "http_or_capture_failure"
                )
                counts[key] += 1
                stats[key] += 1
                continue
            digest = request["blob_sha256"]
            # Parse and verify each body once per station; repeats remain in the
            # poll denominator. A reverting body must still be compared in order.
            if last_digest.get(station) == digest:
                counts["consecutive_identical_body"] += 1
                stats["consecutive_identical_body"] += 1
                stats[last_outcome[station]] += 1
                continue
            last_digest[station] = digest
            body = read_response(request, archive)
            try:
                payload = json.loads(body)
                points, issues = inspect_chart(payload)
            except (TypeError, ValueError, UnicodeError) as err:
                counts["invalid_body_changes"] += 1
                stats["invalid_body_changes"] += 1
                last_outcome[station] = "invalid_response_polls"
                stats[last_outcome[station]] += 1
                examples.setdefault(
                    "invalid_body", {**provenance(request), "error": str(err)[:120]}
                )
                continue
            counts["body_transitions"] += 1
            stats["body_transitions"] += 1
            last_outcome[station] = (
                "nonempty_response_polls" if points else "empty_response_polls"
            )
            stats[last_outcome[station]] += 1
            if points and station in previous_change:
                change_gaps.append(
                    (request["finished"] - previous_change[station]) / 60
                )
            if points:
                previous_change[station] = request["finished"]
            old_points, old_request = previous.get(station, ({}, None))
            revised = [
                (stamp, row)
                for stamp, row in points.items()
                if stamp in old_points and row != old_points[stamp]
            ]
            counts["changed_points_between_responses"] += len(revised)
            for stamp, row in revised:
                if row.get("model") == old_points[stamp].get("model"):
                    counts["changed_points_same_model_label"] += 1
                    if station == 1474:
                        examples.setdefault(
                            "same_model_revision",
                            [
                                {**old_request, "row": old_points[stamp]},
                                {**provenance(request), "row": row},
                            ],
                        )
            previous[station] = points, provenance(request)
            if (station, digest) in seen:
                counts["revisited_body"] += 1
                continue
            seen.add((station, digest))
            stats["distinct_valid_bodies"] += 1
            counts["distinct_valid_station_bodies"] += 1
            for key in payload:
                envelope_keys[key] += 1
            counts.update(issues)
            if not points:
                stats["empty_bodies"] += 1
                examples.setdefault("empty", excerpt(request, station, payload, {}))
                continue
            stats["nonempty_bodies"] += 1
            ordered = sorted(points)
            lead_start.append((ordered[0].timestamp() - request["finished"]) / 3600)
            lead_end.append((ordered[-1].timestamp() - request["finished"]) / 3600)
            if station == 1474:
                examples.setdefault(
                    "overlap",
                    excerpt(
                        request,
                        station,
                        payload,
                        {name: payload[name][:1] for name in SERIES},
                    ),
                )
            for name in SERIES:
                rows = payload[name]
                for a, b in pairwise(rows):
                    if not isinstance(a, dict) or not isinstance(b, dict):
                        continue
                    ta, tb = timestamp(a.get("time")), timestamp(b.get("time"))
                    if ta is None or tb is None:
                        continue
                    hours = (tb - ta).total_seconds() / 3600
                    steps[f"{name}:{hours:g}"] += 1
                    model_steps[f"{a.get('model')}->{b.get('model')}:{hours:g}"] += 1
                    if station == 1474 and a.get("model") != b.get("model"):
                        examples.setdefault(
                            "model_boundary",
                            excerpt(request, station, payload, {name: [a, b]}),
                        )
                    if station == 1474 and hours != 1:
                        examples.setdefault(
                            "nonhourly",
                            excerpt(request, station, payload, {name: [a, b]}),
                        )
            for row in points.values():
                row_keys.update(row.keys())
                icons[str(row.get("icon"))] += 1
                models[str(row.get("model"))] += 1
                for key in FIELDS:
                    kind = value_kind(row, key)
                    fields[f"{row.get('model')}:{key}"][kind] += 1
                    value = row.get(key)
                    if kind == "numeric" and (
                        (key == "humidity" and not 0 <= value <= 100)
                        or (key in ("windSpeed", "precipitation") and value < 0)
                        or (key == "windDirection" and not 0 <= value <= 360)
                        or (key == "pressure" and value <= 0)
                    ):
                        counts[f"suspect_{key}"] += 1
                        examples.setdefault(
                            f"suspect_{key}",
                            excerpt(request, station, payload, {"point": [row]}),
                        )
                if station == 1474:
                    for key, condition in (
                        ("clear_night", row.get("icon") == "ClearSkyNight"),
                        ("missing_humidity", row.get("humidity") is None),
                        (
                            "rain_icon_zero_amount",
                            row.get("icon") == "LightRain"
                            and row.get("precipitation") == 0,
                        ),
                    ):
                        if condition:
                            examples.setdefault(
                                key,
                                excerpt(request, station, payload, {"point": [row]}),
                            )
        # Original comparison excerpts, not a cross-product merger.
        for job in ("xml_forec_en", "xml_forec_is", "gott_forecastStations"):
            request = db.execute(
                "SELECT r.*,b.path,b.raw_bytes FROM requests r JOIN blobs b ON b.sha256=r.blob_sha256 "
                "WHERE job_id=? AND status=200 AND error IS NULL ORDER BY r.id LIMIT 1",
                (job,),
            ).fetchone()
            body = read_response(request, archive)
            if job.startswith("xml"):
                station_xml = ET.fromstring(body).find("station[@id='1474']")
                value = {
                    "attributes": station_xml.attrib,
                    "atime": station_xml.findtext("atime"),
                    "rows": [
                        {v.tag: v.text for v in r}
                        for r in station_xml.findall("forecast")[:2]
                    ],
                }
            else:
                value = next(r for r in json.loads(body) if r["stationId"] == 1474)
            examples[job] = {**provenance(request), "excerpt": value}
        cutoff = db.execute("SELECT MAX(finished) FROM requests").fetchone()[0]
    return {
        "cutoff_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "method": "All individual chart polls in fixed snapshot. Contents/fields/steps count distinct "
        "station-body pairs, not uptime or independent model runs. Identical overlapping points "
        "count once for fields; source series stay separate for steps. Changes compare consecutive "
        "successful differing bodies; model labels are NOT run identities. Naive times interpreted UTC.",
        "counts": dict(sorted(counts.items())),
        "stations": {str(k): dict(v) for k, v in sorted(stations.items())},
        "envelope_keys": dict(envelope_keys),
        "point_keys": dict(row_keys),
        "icons": dict(sorted(icons.items())),
        "models": dict(models),
        "series_steps_hours": dict(sorted(steps.items())),
        "model_steps_hours": dict(sorted(model_steps.items())),
        "fields": {k: dict(v) for k, v in sorted(fields.items())},
        "first_valid_time_hours_from_receipt": distribution(lead_start),
        "last_valid_time_hours_from_receipt": distribution(lead_end),
        "nonempty_body_change_gap_minutes": distribution(change_gaps),
    }, {"examples": examples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "archive", "output", "examples"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    report, evidence = study(args.snapshot, args.archive)
    for path, value in ((args.output, report), (args.examples, evidence)):
        path.write_text(
            json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        )


if __name__ == "__main__":
    main()
