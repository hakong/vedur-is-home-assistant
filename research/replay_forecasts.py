"""Replay full saved chart responses through the actual forecast parser/cache."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path

from custom_components.vedur_is.forecast import (
    CACHE_SECONDS,
    CHECK_SECONDS,
    ForecastCache,
    parse_forecast,
    valid_time,
)

from .audit import distribution, read_response
from .forecast_study import provenance

STATIONS = (1474, 31475, 3470, 3229)


def replay(snapshot, archive, content_max_age=CACHE_SECONDS, *, all_stations=False):
    stations = STATIONS
    if all_stations:
        with closing(
            sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
        ) as db:
            stations = tuple(
                sorted(
                    {
                        job["station_ids"][0]
                        for (definition,) in db.execute("SELECT definition FROM jobs")
                        if (job := json.loads(definition))["kind"] == "gott_forecast"
                    }
                )
            )
    caches = {
        sid: ForecastCache(sid, content_max_age=content_max_age) for sid in stations
    }
    counts = {sid: Counter() for sid in stations}
    results = {sid: Counter() for sid in stations}
    changed = {sid: [] for sid in stations}
    hourly_lengths = {sid: [] for sid in stations}
    horizons = {sid: [] for sid in stations}
    fields, intervals, overlaps = Counter(), Counter(), Counter()
    audited = set()
    boundary_examples = {}
    examples = {}
    sources = {}
    expiry_episodes, open_expiry = [], {}
    with closing(
        sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        jobs = {}
        for row in db.execute("SELECT * FROM jobs"):
            job = json.loads(row["definition"])
            if job["kind"] == "gott_forecast" and job["station_ids"][0] in stations:
                jobs[row["id"]] = job["station_ids"][0]
        for request in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r LEFT JOIN blobs b "
            "ON b.sha256=r.blob_sha256 WHERE finished IS NOT NULL ORDER BY finished,r.id"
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
            if view.expiry_reason == "content_unchanged":
                if view.last_result == "success":
                    if station not in open_expiry:
                        episode = {
                            "station_id": station,
                            "deadline_utc": (
                                view.content_changed_at
                                + timedelta(seconds=content_max_age)
                            ).isoformat(),
                            "first_seen_utc": now.isoformat(),
                            "first_request_id": request["id"],
                            "successful_but_expired_polls": 0,
                        }
                        expiry_episodes.append(episode)
                        open_expiry[station] = episode
                    open_expiry[station]["successful_but_expired_polls"] += 1
            elif episode := open_expiry.pop(station, None):
                episode.update(
                    ended_utc=now.isoformat(),
                    ended_as=view.status,
                    end_request_id=request["id"],
                    minutes_from_deadline=round(
                        (
                            now - datetime.fromisoformat(episode["deadline_utc"])
                        ).total_seconds()
                        / 60,
                        2,
                    ),
                )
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
                identity = (station, request["blob_sha256"])
                if identity not in audited:
                    audited.add(identity)
                    batch = parse_forecast(data, station)
                    overlaps["identical_duplicate_rows"] += batch.identical_duplicates
                    overlaps["nonempty_bodies" if batch.points else "empty_bodies"] += 1
                    for point in batch.points:
                        for field in (
                            "temperature",
                            "dew_point",
                            "humidity",
                            "pressure",
                            "wind_speed",
                            "wind_direction",
                            "condition",
                            "precipitation",
                        ):
                            reading = getattr(point, field)
                            fields[f"{point.model}:{field}:{reading.status}"] += 1
                    for first, second in pairwise(batch.points):
                        hours = (second.time - first.time).total_seconds() / 3600
                        key = f"{first.model}->{second.model}:{hours:g}h"
                        intervals[key] += 1
                        if hours != 1 or first.model != second.model:
                            boundary_examples.setdefault(
                                key,
                                {
                                    **provenance(request),
                                    "station_id": station,
                                    "previous": sources[station][first.time],
                                    "point": sources[station][second.time],
                                    "rain_status": second.precipitation.status,
                                },
                            )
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
                        ("pressure", "pressure"),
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
                horizons[station].append(
                    (view.points[-1].time - now).total_seconds() / 3600
                )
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
        "station_count": len(stations),
        "content_expiry": {
            "episodes": len(expiry_episodes),
            "stations": len({entry["station_id"] for entry in expiry_episodes}),
            "successful_but_expired_polls": sum(
                entry["successful_but_expired_polls"] for entry in expiry_episodes
            ),
            "ending_states": dict(
                Counter(
                    entry.get("ended_as", "ongoing_at_cutoff")
                    for entry in expiry_episodes
                )
            ),
            "episode_records": expiry_episodes,
        },
        "full_horizon": {
            "method": "All parsed points, including past and non-hourly points; "
            "each station/body pair counted once. Not independent forecasts or uptime. "
            "Repeated responses still traverse the cache at every poll.",
            "distinct_successful_station_bodies": len(audited),
            "bodies_and_duplicates": dict(overlaps),
            "field_status_counts": dict(sorted(fields.items())),
            "adjacent_model_steps": dict(sorted(intervals.items())),
            "boundary_examples": boundary_examples,
        },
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
                "available_horizon_hours": distribution(horizons[sid]),
            }
            for sid in stations
        },
        "examples": examples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "archive", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--content-max-age", type=float, default=CACHE_SECONDS)
    parser.add_argument("--all-stations", action="store_true")
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(
            replay(
                args.snapshot,
                args.archive,
                args.content_max_age,
                all_stations=args.all_stations,
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
