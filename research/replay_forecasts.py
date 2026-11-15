"""Replay full saved chart responses through the actual forecast parser/cache."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from custom_components.vedur_is.forecast import (
    CACHE_SECONDS,
    CHECK_SECONDS,
    ForecastCache,
    valid_time,
)

from .audit import distribution, read_response
from .forecast_study import provenance

STATIONS = (1474, 31475, 3470, 3229)


def replay(snapshot, archive, content_max_age=CACHE_SECONDS):
    caches = {
        sid: ForecastCache(sid, content_max_age=content_max_age) for sid in STATIONS
    }
    counts = {sid: Counter() for sid in STATIONS}
    results = {sid: Counter() for sid in STATIONS}
    changed = {sid: [] for sid in STATIONS}
    hourly_lengths = {sid: [] for sid in STATIONS}
    examples = {}
    sources = {}
    with closing(
        sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        jobs = {}
        for row in db.execute("SELECT * FROM jobs"):
            job = json.loads(row["definition"])
            if job["kind"] == "gott_forecast" and job["station_ids"][0] in STATIONS:
                jobs[row["id"]] = job["station_ids"][0]
        for request in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r LEFT JOIN blobs b "
            "ON b.sha256=r.blob_sha256 ORDER BY finished,r.id"
        ):
            if request["job_id"] not in jobs:
                continue
            station = jobs[request["job_id"]]
            cache = caches[station]
            now = datetime.fromtimestamp(request["finished"], UTC)
            args = {
                "request_id": request["id"],
                "now": now,
                "monotonic": now.timestamp(),
            }
            previous_change = cache.content_changed_at
            error, data = None, None
            if request["error"]:
                error = "transport_failure"
            elif request["status"] != 200:
                error = f"http_{request['status']}"
            elif request["truncated"] or not request["blob_sha256"]:
                error = "missing_or_truncated_body"
            else:
                try:
                    data = json.loads(read_response(request, archive))
                except (ValueError, UnicodeError):
                    error = "invalid_json"
            if error:
                cache.fail(error, **args)
            else:
                cache.update(data, **args)
            view = cache.view(now, now.timestamp())
            counts[station][view.status] += 1
            results[station][view.last_result] += 1
            if (
                previous_change is not None
                and view.content_changed_at != previous_change
            ):
                changed[station].append(
                    (view.content_changed_at - previous_change).total_seconds() / 3600
                )
            if view.last_result in {"success", "empty"}:
                sources[station] = {
                    valid_time(row["time"]): row
                    for series in ("today", "nextDays")
                    for row in data[series]
                }
            if view.points:
                assert view.model_issue_time is None
                assert (now - view.content_changed_at).total_seconds() < content_max_age
                assert (now - view.last_success_at).total_seconds() < CHECK_SECONDS
                assert view.points[0].time >= now
                for point in view.points:
                    row = sources[station][point.time]
                    for field, key in (
                        ("temperature", "temperature"),
                        ("dew_point", "dewPoint"),
                        ("humidity", "humidity"),
                        ("wind_speed", "windSpeed"),
                        ("wind_direction", "windDirection"),
                        ("precipitation", "precipitation"),
                    ):
                        value = getattr(point, field).value
                        assert value is None or value == row[key], (
                            "Value lacks same-point source lineage"
                        )
                    rain = point.precipitation
                    if rain.value is not None:
                        assert (rain.end - rain.start).total_seconds() == 3600
                        assert (
                            row["model"]
                            == sources[station][rain.start]["model"]
                            == "ig"
                        )
                assert all(
                    (b.time - a.time).total_seconds() == 3600
                    for a, b in pairwise(view.hourly_points)
                )
                hourly_lengths[station].append(len(view.hourly_points))
            if view.status not in {"available", "missing"}:
                examples.setdefault(
                    f"{station}:{view.status}",
                    {
                        **provenance(request),
                        "result": view.last_result,
                        "content_changed_at": view.content_changed_at.isoformat()
                        if view.content_changed_at
                        else None,
                    },
                )
        cutoff = db.execute("SELECT MAX(finished) FROM requests").fetchone()[0]
    return {
        "cutoff_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "cache_seconds": content_max_age,
        "check_seconds": CHECK_SECONDS,
        "method": "Full archived bodies, every poll, actual forecast parser/cache. "
        "Receipt-time replay; epoch elapsed time stands in for monotonic time. "
        "Counts are poll samples, not time-weighted uptime or meteorological accuracy. "
        "Numeric lineage, valid times, lease age and hourly spacing asserted. No HTTP/HA timers exercised.",
        "stations": {
            str(sid): {
                "polls": sum(counts[sid].values()),
                "status_counts": dict(counts[sid]),
                "result_counts": dict(results[sid]),
                "substantive_change_gap_hours": distribution(changed[sid]),
                "hourly_prefix_point_count": distribution(hourly_lengths[sid]),
            }
            for sid in STATIONS
        },
        "examples": examples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "archive", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--content-max-age", type=float, default=CACHE_SECONDS)
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(replay(args.snapshot, args.archive, args.content_max_age), indent=2)
        + "\n"
    )


if __name__ == "__main__":
    main()
