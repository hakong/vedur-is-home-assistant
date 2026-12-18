"""Save the trial's cached HA forecasts and compare with independent chart captures."""

import argparse
import json
import sqlite3
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from .audit import read_response
from .check_live_pilot import expected_forecast, num, rows
from .parallel_ha import HomeAssistant, RequestError
from .parallel_release import DOMAIN
from .rain_comparison import epoch

STATIONS = (1470, 1474, 31475)
ACTION = "/api/services/weather/get_forecasts?return_response"
LOOKAROUND_SECONDS = 45 * 60
POINT_SECONDS = 3600
METRIC_UNITS = {
    "temperature_unit": "°C",
    "pressure_unit": "hPa",
    "wind_speed_unit": "m/s",
    "precipitation_unit": "mm",
}
PROVENANCE = (
    "forecast_station_id",
    "source",
    "data_kind",
    "data_status",
    "last_result",
    "last_successful_check",
    "content_changed_at",
    "forecast_start",
    "forecast_end",
    "expiry_reason",
    *METRIC_UNITS,
)
CURRENT_FIELDS = (
    "temperature",
    "dew_point",
    "wind_speed",
    "wind_gust_speed",
    "wind_bearing",
    "pressure",
    "precipitation",
    "humidity",
)


def now():
    return datetime.now(UTC).isoformat()


def inventory(config, trial, output):
    # Keep only fixed forecast entities from the installed parallel domain.
    registry = json.loads((config / ".storage/core.entity_registry").read_text())[
        "data"
    ]["entities"]
    fixed = {f"{sid}_gottvedur_highchart_hourly": sid for sid in STATIONS}
    entities = {
        str(fixed[entity["unique_id"]]): entity["entity_id"]
        for entity in registry
        if entity["platform"] == DOMAIN
        and entity["disabled_by"] is None
        and entity["entity_id"].startswith("weather.")
        and entity["unique_id"] in fixed
    }
    if set(entities) != set(map(str, STATIONS)) or len(set(entities.values())) != len(
        STATIONS
    ):
        raise ValueError("Expected the three enabled fixed trial forecasts")
    ends = json.loads(trial.read_text())["ends_utc"]
    write_new(output, {"entities": entities, "started_utc": now(), "ends_utc": ends})


def write_new(path, payload):
    with path.open("x") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def state(ha, entity_id):
    response = ha.request(f"/api/states/{entity_id}", timeout=8)
    attrs = response["attributes"]
    return {
        "state": response["state"],
        "attrs": {key: attrs[key] for key in PROVENANCE if key in attrs},
        "has_current_fields": any(key in attrs for key in CURRENT_FIELDS),
    }


def action(ha, entity_ids):
    reply = ha.request(ACTION, {"type": "hourly", "entity_id": entity_ids}, timeout=12)
    result = reply.get("service_response")
    if not isinstance(result, dict):
        raise RequestError("Missing forecast action response")
    return result


def capture(ha, entities):
    before = {entity: state(ha, entity) for entity in entities.values()}
    started = now()
    errors = {}
    try:
        forecasts = action(ha, list(entities.values()))
    except RequestError:
        # One unavailable target should not hide evidence from its neighbors.
        forecasts = {}
        for entity in entities.values():
            try:
                forecasts.update(action(ha, [entity]))
            except RequestError as error:
                errors[entity] = str(error)
    finished = now()
    after = {entity: state(ha, entity) for entity in entities.values()}
    return {
        "started_utc": started,
        "finished_utc": finished,
        "stations": {
            sid: {
                **after[entity],
                "stable": before[entity] == after[entity],
                "forecast": forecasts.get(entity, {}).get("forecast"),
                "error": errors.get(entity),
            }
            for sid, entity in entities.items()
        },
    }


def capture_to(plan, output):
    settings = json.loads(plan.read_text())
    if now_epoch() >= epoch(settings["ends_utc"]):
        return
    with HomeAssistant() as ha:
        result = capture(ha, settings["entities"])
    with output.open("a") as f:
        f.write(json.dumps(result, separators=(",", ":")) + "\n")
    print(
        json.dumps(
            {
                "finished_utc": result["finished_utc"],
                "stations": {
                    sid: {
                        "points": len(item["forecast"] or []),
                        "status": item["attrs"].get("data_status"),
                        "stable": item["stable"],
                    }
                    for sid, item in result["stations"].items()
                },
            }
        )
    )


def now_epoch():
    return datetime.now(UTC).timestamp()


def chart_rows(payload):
    result = {}
    if not isinstance(payload, dict):
        return {}
    for series in ("today", "nextDays"):
        if not isinstance(payload.get(series), list):
            return {}
        for row in payload[series]:
            time = epoch(row.get("time")) if isinstance(row, dict) else None
            if time is None or (time in result and result[time] != row):
                return {}
            result[time] = row
    return result


def read_charts(archive, station_ids, start, stop):
    charts = defaultdict(list)
    path = archive / "index.sqlite3"
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for sid in station_ids:
            for request in db.execute(
                "SELECT r.*, b.path, b.raw_bytes FROM requests r JOIN blobs b ON b.sha256=r.blob_sha256 "
                "WHERE r.job_id=? AND status=200 AND truncated=0 AND r.finished BETWEEN ? AND ? "
                "ORDER BY r.finished, r.id",
                (f"gott_forecast_{sid}", start, stop),
            ):
                body = read_response(request, archive)
                try:
                    payload = json.loads(body)
                except (ValueError, UnicodeError):
                    continue
                if raw := chart_rows(payload):
                    charts[sid].append((request["finished"], request["id"], raw))
    return charts


def compare_points(points, stamps, raw, started, finished, attributes):
    times = sorted(raw)
    # Starts immediately after "now" can move one step during the service call.
    prefix_ok = False
    for at in (started, finished, stamps[0]):
        if not started <= at <= finished:
            continue
        expected = []
        for t in times[bisect_left(times, at) :]:
            if expected and t - expected[-1] != POINT_SECONDS:
                break
            expected.append(t)
        prefix_ok |= stamps == expected
    if not prefix_ok:
        return {"reason": "different_hourly_prefix"}
    fields = Counter()
    first = None
    for time, point in zip(stamps, points, strict=True):
        position = bisect_left(times, time)
        previous = (
            raw[times[position - 1]]
            if position and time - times[position - 1] == POINT_SECONDS
            else {}
        )
        for key, expected, unit_ok in expected_forecast(
            raw[time], previous, time, attributes, include_pressure=True
        ):
            shown = point.get(key)
            if expected is None or key == "condition":
                match = shown == expected
            else:
                match = unit_ok and num(shown) and abs(shown - expected) <= 0.051
            if not match:
                fields[key] += 1
                if first is None:
                    first = {
                        "field": key,
                        "datetime": point["datetime"],
                        "shown": shown,
                        "expected": expected,
                    }
    if first is None:
        return None
    first_amount_omitted = (
        fields == {"precipitation": 1}
        and first["datetime"] == points[0]["datetime"]
        and first["shown"] is None
    )
    return {
        "reason": "only_first_amount_omitted"
        if first_amount_omitted
        else "different_hourly_values",
        "fields": dict(fields),
        "first": first,
    }


def classify(item, sid, charts, receipts, started, finished):
    attrs, points = item["attrs"], item["forecast"]
    if not item["stable"]:
        return "changed_during_capture", {}
    if item["has_current_fields"] or item["state"] not in {"unknown", "unavailable"}:
        return "forecast_used_as_current", {}
    if not points:
        status = attrs.get("data_status", item["state"])
        if status in {"available", "retained"}:
            return "empty_while_available", {"error": item["error"]}
        return f"empty:{status}", {}
    if attrs.get("forecast_station_id") != int(sid):
        return "wrong_station", {}
    if (
        attrs.get("source") not in {"gottvedur_highchart", "vedur_is_forecast"}
        or attrs.get("data_kind") != "forecast_only"
    ):
        return "wrong_product", {}
    if any(
        attrs.get(key) != unit
        for key, unit in METRIC_UNITS.items()
        if key != "wind_speed_unit"
    ) or attrs.get("wind_speed_unit") not in {"m/s", "km/h"}:
        return "unsupported_display_units", {}
    stamps = [
        epoch(point.get("datetime")) if isinstance(point, dict) else None
        for point in points
    ]
    if (
        None in stamps
        or any(b - a != POINT_SECONDS for a, b in pairwise(stamps))
        or stamps[0] < started
    ):
        return "invalid_hourly_timestamps", {}
    checked = epoch(attrs.get("last_successful_check"))
    changed = epoch(attrs.get("content_changed_at"))
    if checked is None or changed is None:
        return "missing_cache_times", {}
    if started - checked >= 3600 or started - changed >= 4 * 3600:
        return "returned_past_expiry", {}
    lower = bisect_left(receipts, checked - LOOKAROUND_SECONDS)
    upper = bisect_right(receipts, checked + LOOKAROUND_SECONDS)
    differences = {}
    for receipt, request, raw in charts[lower:upper]:
        mismatch = compare_points(points, stamps, raw, started, finished, attrs)
        if mismatch is None:
            return (
                "matched_by_check" if receipt <= checked else "matched_later_poll"
            ), {"points": len(points)}
        differences[request] = mismatch
    if not differences:
        return "no_nearby_capture", {}
    # A different chart may have trimmed the predecessor. An otherwise exact
    # match does not verify that HA received it, or that the amount was correct.
    reason = (
        "unverified_first_interval"
        if any(d["reason"] == "only_first_amount_omitted" for d in differences.values())
        else "unmatched_chart_version"
    )
    return reason, {"candidate_differences": differences}


def compare(capture_path, archive):
    captures = list(rows(capture_path))
    if not captures:
        raise ValueError("No complete forecast snapshots")
    start = epoch(captures[0]["started_utc"])
    stop = epoch(captures[-1]["finished_utc"])
    station_ids = set().union(*(item["stations"] for item in captures))
    charts = read_charts(
        archive,
        station_ids,
        start - 3600 - LOOKAROUND_SECONDS,
        stop + LOOKAROUND_SECONDS,
    )
    receipts = {sid: [stamp for stamp, _, _ in items] for sid, items in charts.items()}
    counts, examples = defaultdict(Counter), []
    for sample in captures:
        for sid, item in sample["stations"].items():
            outcome, evidence = classify(
                item,
                sid,
                charts[sid],
                receipts.get(sid, []),
                epoch(sample["started_utc"]),
                epoch(sample["finished_utc"]),
            )
            counts[sid][outcome] += 1
            counts[sid]["hourly_points_matched"] += evidence.get("points", 0)
            if not outcome.startswith(("matched_", "empty:")) and len(examples) < 20:
                examples.append(
                    {
                        "station": sid,
                        "time": sample["started_utc"],
                        "result": outcome,
                        **evidence,
                    }
                )
    return {
        "first": captures[0]["started_utc"],
        "last": captures[-1]["finished_utc"],
        "samples": len(captures),
        "by_station": counts,
        "examples": examples,
        "method": "Compare complete hourly prefixes, values and unknown fields to each whole nearby chart. "
        "An unverified first interval is not an exact match. Unmatched chart versions can reflect "
        "independent polling; they are not automatically bugs.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, arguments in (
        ("inventory", ("config", "trial", "output")),
        ("capture", ("plan", "output")),
        ("compare", ("snapshots", "archive", "output")),
    ):
        cli = commands.add_parser(name)
        for argument in arguments:
            cli.add_argument(argument, type=Path)
    args = parser.parse_args()
    if args.command == "inventory":
        inventory(args.config, args.trial, args.output)
    elif args.command == "capture":
        capture_to(args.plan, args.output)
    else:
        result = compare(args.snapshots, args.archive)
        write_new(args.output, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
