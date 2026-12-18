"""Join the comparison entities' Recorder history to captured provider replies."""

import argparse
import json
import math
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .audit import read_response, utc_time
from .rain_comparison import detail_total
from .replay_official_hourly_rain import official_amount


def normalize(value, field, unit):
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    native = {
        "t": "°C",
        "td": "°C",
        "rh": "%",
        "f": "m/s",
        "fg": "m/s",
        "d": "°",
        "p": "hPa",
        "ps": "hPa",
        "precipitation": "mm",
    }[field]
    if unit == native:
        return number
    if native == "°C" and unit == "°F":
        return (number - 32) * 5 / 9
    factor = {
        ("m/s", "km/h"): 1 / 3.6,
        ("m/s", "mph"): 0.44704,
        ("m/s", "kn"): 1852 / 3600,
        ("hPa", "inHg"): 33.8638866667,
        ("hPa", "Pa"): 0.01,
        ("mm", "in"): 25.4,
    }.get((native, unit))
    return number * factor if factor else None


def load_evidence(archive, start, stop, entities):
    wanted = defaultdict(set)
    rain_stations = set()
    for item in entities:
        sid, kind = item["station_id"], item["kind"]
        if kind == "observation":
            wanted[sid].add(item["field"])
        elif kind == "rain":
            rain_stations.add(sid)
    versions = defaultdict(list)
    counts = Counter()
    with closing(
        sqlite3.connect(
            f"{(archive / 'index.sqlite3').resolve().as_uri()}?mode=ro", uri=True
        )
    ) as db:
        db.row_factory = sqlite3.Row
        for request in db.execute(
            "SELECT r.*, b.path, b.raw_bytes FROM requests r "
            "LEFT JOIN blobs b ON b.sha256=r.blob_sha256 "
            "WHERE r.finished BETWEEN ? AND ? "
            "AND (r.job_id IN ('official_10min','official_hour') OR r.job_id GLOB 'gott_details_*') "
            "ORDER BY r.finished, r.id",
            (start.timestamp() - 7200, stop.timestamp() + 3600),
        ):
            job = request["job_id"]
            sid = (
                int(job.rsplit("_", 1)[1]) if job.startswith("gott_details_") else None
            )
            if sid is not None and sid not in rain_stations:
                continue
            product = "observations" if job == "official_10min" else "rain"
            if (
                request["status"] != 200
                or request["truncated"]
                or not request["blob_sha256"]
            ):
                counts[f"{product}:http_or_capture_failure"] += 1
                continue
            raw = read_response(request, archive)
            try:
                body = json.loads(raw)
            except (ValueError, UnicodeError):
                counts[f"{product}:invalid_json"] += 1
                continue
            if not isinstance(body, list):
                counts[f"{product}:not_a_reading_list"] += 1
                continue
            counts[f"{product}:reading_response"] += 1
            received = request["finished"]
            if job == "official_hour":
                stations = Counter(
                    row["station"]
                    for row in body
                    if isinstance(row, dict) and type(row.get("station")) is int
                )
                for row in body:
                    if not isinstance(row, dict) or type(row.get("station")) is not int:
                        continue
                    station = row["station"]
                    if station not in rain_stations or stations[station] != 1:
                        continue
                    end = utc_time(row.get("time"))
                    if end is None or end.timestamp() % 3600:
                        continue
                    amount, result = official_amount(row, end.timestamp(), received)
                    if result == "amount":
                        versions[station, end, "r"].append((received, amount))
                continue
            if sid is not None:
                query = parse_qs(urlsplit(request["url"]).query)
                end = utc_time(query.get("hour", [None])[0])
                if end is not None:
                    result, amount = detail_total(body, sid, end.timestamp())
                    counts[f"rain:{result}"] += 1
                    if result == "amount":
                        versions[sid, end, "precipitation"].append((received, amount))
                continue
            for row in body:
                if not isinstance(row, dict) or row.get("station") not in wanted:
                    continue
                end = utc_time(row.get("time"))
                if end is None:
                    continue
                sid = row["station"]
                for field in wanted[sid]:
                    value = row.get(field)
                    if type(value) in (int, float) and finite(value):
                        versions[sid, end, field].append((received, value))
    return versions, dict(counts)


def finite(value):
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def evidence_status(value, recorded, versions):
    if not versions:
        return "not_sampled"
    matches = [
        time
        for time, number in versions
        if math.isclose(number, value, rel_tol=1e-8, abs_tol=0.001)
    ]
    if any(time <= recorded for time in matches):
        return "matched_by_recording"
    if matches:
        return "matched_later_poll"
    return "different_saved_values"


def outside_age_limit(kind, end, recorded, attrs):
    age = (recorded - end).total_seconds()
    if kind == "rain":
        return not 0 <= age < 90 * 60
    # Older exports lack the per-sample expiry used by slower stations.
    expires = utc_time(attrs.get("expires_at")) or end + timedelta(minutes=30)
    return not -120 <= age < 70 * 60 or recorded >= expires


def check(trial, history, archive, cutoff):
    start = datetime.fromisoformat(trial["started_utc"])
    stop = min(cutoff, datetime.fromisoformat(trial["ends_utc"]))
    by_id = {item["entity_id"]: item for item in trial["entities"]}
    versions, polls = load_evidence(archive, start, stop, by_id.values())
    results = {entity: Counter() for entity in by_id}
    timestamps = defaultdict(lambda: defaultdict(set))
    examples = []
    for path in sorted(history.glob("*.json")):
        for group in json.loads(path.read_text()):
            for row in group:
                entity = row["entity_id"]
                meta = by_id[entity]
                counts = results[entity]
                recorded = utc_time(row.get("last_updated") or row.get("last_changed"))
                if recorded is None or not start <= recorded <= stop:
                    continue
                attrs, value = row.get("attributes", {}), row["state"]
                kind, sid, field = meta["kind"], meta["station_id"], meta["field"]
                if kind.endswith("_status") or value in {"unknown", "unavailable"}:
                    counts[f"state:{value}"] += 1
                    continue
                if kind == "legacy" and attrs.get("observation_station_id") not in (
                    None,
                    sid,
                ):
                    counts["substituted_station"] += 1
                    continue
                end = utc_time(
                    attrs.get("period_end" if kind == "rain" else "observation_time")
                )
                value = normalize(value, field, attrs.get("unit_of_measurement"))
                if end is None or value is None:
                    counts["missing_time_or_unit"] += 1
                    continue
                official_rain = (
                    kind == "rain"
                    and attrs.get("source_product") == "official_aws_hourly"
                )
                key = (sid, end, "r" if official_rain else field)
                timestamps[kind][key].add(value)
                if kind == "legacy":
                    counts["numeric"] += 1
                    continue
                counts[f"freshness:{attrs.get('data_status')}"] += 1
                if outside_age_limit(kind, end, recorded, attrs):
                    counts["outside_age_limit"] += 1
                if kind == "rain" and utc_time(
                    attrs.get("period_start")
                ) != end - timedelta(hours=1):
                    counts["wrong_interval"] += 1
                source_field = "precipitation" if kind == "rain" else field
                source = (
                    "website_hourly_precipitation"
                    if kind == "rain"
                    else "official_aws_10min"
                )
                if official_rain:
                    source, source_field = "official_aws_hourly", "r"
                    if attrs.get("count_measurements") != 6:
                        counts["incomplete_hour"] += 1
                if (
                    attrs.get("station_id"),
                    attrs.get("source_field"),
                    attrs.get("source_product"),
                ) != (sid, source_field, source):
                    counts["wrong_provenance"] += 1
                outcome = evidence_status(
                    value, recorded.timestamp(), versions.get(key)
                )
                counts[outcome] += 1
                if (
                    outcome in {"different_saved_values", "not_sampled"}
                    and len(examples) < 12
                ):
                    examples.append(
                        {
                            "entity": entity,
                            "source_end": end.isoformat(),
                            "recorded_at": recorded.isoformat(),
                            "value_native": value,
                            "collector_values": sorted(
                                {v for _, v in versions.get(key, [])}
                            ),
                            "result": outcome,
                        }
                    )
    legacy = Counter()
    for key in timestamps["legacy"].keys() & timestamps["observation"].keys():
        if any(
            math.isclose(old, new, rel_tol=1e-8, abs_tol=0.001)
            for old in timestamps["legacy"][key]
            for new in timestamps["observation"][key]
        ):
            legacy["shared_timestamps_with_matching_value"] += 1
        else:
            legacy["shared_timestamps_with_different_values"] += 1
    return {
        "window_utc": [start.isoformat(), stop.isoformat()],
        "collector_responses": polls,
        "by_kind": {
            kind: dict(
                sum((results[k] for k in by_id if by_id[k]["kind"] == kind), Counter())
            )
            for kind in sorted({item["kind"] for item in by_id.values()})
        },
        "by_entity": {key: dict(value) for key, value in results.items()},
        "legacy_comparison": dict(legacy),
        "missing_recorder_series": [key for key, value in results.items() if not value],
        "examples": examples,
        "method": "Match exact station, field and source timestamp. A later match "
        "or missing sample is not a processing mismatch; the collector and HA "
        "poll independently. Legacy rain rates and forecast points are excluded.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    trial = json.loads(args.trial.read_text())
    report = check(trial, args.history, args.archive, datetime.now(UTC))
    with args.output.open("x") as handle:
        json.dump(report, handle, indent=2)
    print(
        json.dumps(
            {"window_utc": report["window_utc"], "by_kind": report["by_kind"]}, indent=2
        )
    )


if __name__ == "__main__":
    main()
