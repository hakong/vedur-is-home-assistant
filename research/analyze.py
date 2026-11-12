"""Offline evidence profiles from a fixed collector snapshot and raw bodies."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from statistics import median
import xml.etree.ElementTree as ET

from .collector import parse_body
from .indexing import normalize_time

CORE = {
    "temperature": ("t", "T", "temperature"),
    "humidity": ("rh", "RH", "humidity"),
    "dew_point": ("td", "TD", "dewPoint"),
    "wind_speed": ("f", "F", "windSpeed"),
    "gust": ("fg", "FG", "maxWindGust"),
    "direction": ("d", "D", "windDirection"),
    "pressure": ("p", "P", "pressure"),
    "precipitation": ("r", "R", "precipitation"),
}
META = {
    "created_time",
    "name",
    "stationName",
    "stationDisplayName",
    "year",
    "month",
    "day",
    "hour",
    "minute",
}


def epoch(value):
    value = normalize_time(value)
    return datetime.fromisoformat(value).timestamp() if value else None


def numeric(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except ValueError:
        return None


def stats(values):
    values = sorted(values)
    if not values:
        return dict(n=0)
    return dict(
        n=len(values),
        min=values[0],
        median=median(values),
        p95=values[math.ceil(0.95 * len(values)) - 1],
        max=values[-1],
    )


def core(record):
    return {
        key: next((record[f] for f in fields if f in record), None)
        for key, fields in CORE.items()
    }


def family(job):
    if job["kind"] == "gott_observation":
        return "gott_latest"
    if job["kind"] == "gott_forecast":
        return "gott_chart"
    if job["kind"] == "detail":
        return "gott_details_current" if job["hour_offset"] else "gott_details_previous"
    return job["id"]


def records(job, payload):
    """Yield product, station, timestamp key, record, forecast flag, issue time."""
    kind, product = job["kind"], family(job)
    if kind == "official_observation":
        for record in payload:
            yield product, str(record["station"]), "time", record, False, None
    elif kind in {"xml_obs", "xml_forec"}:
        for station in payload.findall("station"):
            sid = station.get("id", "unknown")
            if kind == "xml_obs":
                yield (
                    product,
                    sid,
                    "time",
                    {v.tag: v.text for v in station},
                    False,
                    None,
                )
            else:
                for record in station.findall("forecast"):
                    yield (
                        product,
                        sid,
                        "ftime",
                        {v.tag: v.text for v in record},
                        True,
                        station.findtext("atime"),
                    )
    elif kind == "gott_observation":
        yield product, str(payload["station"]), "observationTime", payload, False, None
    elif kind == "detail":
        for record in payload if isinstance(payload, list) else [payload]:
            yield (
                product,
                str(record.get("station", job["station_ids"][0])),
                "observationTime",
                record,
                False,
                None,
            )
    elif kind == "gott_forecast":
        for key in ("today", "nextDays"):
            for record in payload.get(key, []):
                yield (
                    product + "_" + key,
                    str(job["station_ids"][0]),
                    "time",
                    record,
                    True,
                    payload.get("forecastTime"),
                )
    elif kind == "gott_batch_observation":
        for record in payload:
            yield (
                product,
                str(record["stationId"]),
                "lastObservationTime",
                record,
                False,
                None,
            )
    elif kind == "gott_batch_forecast":
        for station in payload:
            for key in ("hourlyForecasts", "nextDaysForecasts"):
                for record in station.get(key, []):
                    yield (
                        product + "_" + key,
                        str(station["stationId"]),
                        "time",
                        record,
                        True,
                        None,
                    )


def dump(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    )


def write_csv(path, rows):
    rows = list(rows)
    if not rows:
        return
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    k: json.dumps(v, ensure_ascii=False)
                    if isinstance(v, (dict, list))
                    else v
                    for k, v in row.items()
                }
            )


class Profile:
    def __init__(self):
        self.fields = defaultdict(
            lambda: dict(
                seen=0, types=Counter(), states=Counter(), numbers=[], strings=Counter()
            )
        )
        self.versions = set()
        self.times = {}
        self.returned = 0
        self.time_invalid = 0
        self.naive = 0
        self.anomalies = Counter()
        self.examples = {}
        self.first_seen_ages = []
        self.created_delays = []
        self.latest_created = []
        self.rows = 0
        self.poll_records = 0
        self.latest = None
        self.expected_responses = 0

    def add(self, record, key, first, last, weight, request, forecast):
        self.poll_records += weight
        digest = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).digest()
        stamp = epoch(record.get(key))
        if stamp is not None and stamp in self.times:
            entry = self.times[stamp]
            entry["first"] = min(first, entry["first"])
            if last >= entry["last"]:
                entry.update(last=last, core=core(record), record=record)
        if stamp is not None and (
            self.latest is None or (last, stamp) >= self.latest[:2]
        ):
            self.latest = (last, stamp, request, core(record))
        if digest in self.versions:
            return
        self.versions.add(digest)
        self.rows += 1
        if stamp is None:
            self.time_invalid += 1
        else:
            raw = record[key]
            self.naive += int(
                datetime.fromisoformat(raw.replace("Z", "+00:00")).tzinfo is None
            )
            values = {k: v for k, v in record.items() if k not in META}
            fingerprint = hashlib.sha256(
                json.dumps(values, sort_keys=True).encode()
            ).digest()
            entry = self.times.setdefault(
                stamp,
                dict(
                    first=first,
                    last=last,
                    hashes=set(),
                    example=request,
                    core=core(record),
                    record=record,
                ),
            )
            entry["first"] = min(entry["first"], first)
            entry["hashes"].add(fingerprint)
            if last >= entry["last"]:
                entry.update(last=last, core=core(record), record=record)
            if self.latest is None or (last, stamp) >= self.latest[:2]:
                self.latest = (last, stamp, request, core(record))
            if not forecast:
                age = (first - stamp) / 60
                self.first_seen_ages.append(age)
                for label, condition in (
                    ("future_over_60min", age < -60),
                    ("future_up_to_60min", -60 <= age < 0),
                    ("older_than_3h", age > 180),
                ):
                    if condition:
                        self.anomalies[label] += 1
                        self.examples.setdefault(label, request)
                created = epoch(record.get("created_time"))
                if created is not None:
                    self.created_delays.append((created - stamp) / 60)
                    self.latest_created.append((first - created) / 60)
        for field, value in record.items():
            item = self.fields[field]
            item["seen"] += 1
            item["types"][type(value).__name__] += 1
            item["states"][
                "null"
                if value is None
                else "empty"
                if value == ""
                else "question"
                if value == "?"
                else "present"
            ] += 1
            num = numeric(value)
            if num is not None:
                item["numbers"].append(num)
            elif isinstance(value, str):
                item["strings"][value] += 1
        humidity = numeric(core(record)["humidity"])
        if humidity is not None and not 0 <= humidity <= 100:
            self.anomalies["humidity_outside_0_100"] += 1
            self.examples.setdefault("humidity_outside_0_100", request)


def compare(a, b, fields):
    output = {
        field: dict(matched=0, missing=0, deltas=[], examples=[]) for field in fields
    }
    for key in a.keys() & b.keys():
        for field in fields:
            va, vb = numeric(a[key][field]), numeric(b[key][field])
            item = output[field]
            if va is None or vb is None:
                item["missing"] += 1
            else:
                delta = abs(va - vb)
                item["deltas"].append(delta)
                item["matched"] += int(delta < 1e-8)
                if delta > 1e-8 and len(item["examples"]) < 3:
                    item["examples"].append(
                        dict(
                            station=key[0],
                            time=datetime.fromtimestamp(
                                key[1], timezone.utc
                            ).isoformat(),
                            a=va,
                            b=vb,
                        )
                    )
    for item in output.values():
        item["absolute_delta"] = stats(item.pop("deltas"))
    return output


def analyze(snapshot, archive, out):
    out.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f"file:{snapshot.resolve()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    jobs = {
        r["id"]: json.loads(r["definition"]) for r in db.execute("SELECT * FROM jobs")
    }
    meta = dict(db.execute("SELECT key,value FROM meta"))
    cutoff = db.execute("SELECT MAX(finished) FROM requests").fetchone()[0]
    profiles = defaultdict(Profile)
    endpoints = []
    caches = defaultdict(
        lambda: dict(age=[], directives=Counter(), date_delta=[], etags=0)
    )
    previous = {}
    gaps = defaultdict(list)
    hours = defaultdict(Counter)
    for row in db.execute(
        "SELECT id,job_id,started,finished,status,provider_status,error,parser_error,elapsed,headers FROM requests ORDER BY id"
    ):
        product = family(jobs[row["job_id"]])
        if row["job_id"] in previous:
            gaps[row["job_id"]].append(row["started"] - previous[row["job_id"]])
        previous[row["job_id"]] = row["started"]
        if jobs[row["job_id"]]["kind"] == "detail":
            minute = (
                datetime.fromtimestamp(row["started"], timezone.utc).minute // 15 * 15
            )
            hours[(product, str(jobs[row["job_id"]]["station_ids"][0]))][
                (minute, row["provider_status"] or row["status"])
            ] += 1
        if row["headers"]:
            headers = json.loads(row["headers"])
            item = caches[product]
            age = numeric(headers.get("age"))
            if age is not None:
                item["age"].append(age)
            item["directives"][headers.get("cache-control", "<absent>")] += 1
            item["etags"] += int("etag" in headers)
    for row in db.execute(
        "SELECT job_id,COUNT(*) attempts,MIN(started) first,MAX(finished) last,SUM(status=200) http_200,SUM(status=204) http_204,SUM(provider_status IS NOT NULL) provider_errors,SUM(error IS NOT NULL) transport_errors,SUM(parser_error IS NOT NULL) parser_errors,SUM(status>=500) http_5xx,MAX(started-scheduled_at) max_schedule_lag FROM requests GROUP BY job_id ORDER BY job_id"
    ):
        job = jobs[row["job_id"]]
        endpoints.append(
            {
                **dict(row),
                "kind": job["kind"],
                "url": job["url"],
                "method": "POST" if job.get("body") else "GET",
                "nominal_seconds": job["interval"],
                "observed_gap_seconds": stats(gaps[row["job_id"]]),
            }
        )
    write_csv(out / "endpoints.csv", endpoints)
    dump(out / "endpoints.json", endpoints)
    for endpoint in endpoints:
        job = jobs[endpoint["job_id"]]
        if job["kind"] in {
            "metadata",
            "cap_index",
            "cap_detailed",
            "cap_json",
            "cap_xml",
        }:
            continue
        products = [family(job)]
        if job["kind"] == "gott_forecast":
            products = [family(job) + "_" + key for key in ("today", "nextDays")]
        elif job["kind"] == "gott_batch_forecast":
            products = [
                family(job) + "_" + key
                for key in ("hourlyForecasts", "nextDaysForecasts")
            ]
        for product in products:
            for sid in job["station_ids"]:
                profiles[(product, str(sid))].expected_responses += endpoint["attempts"]
    groups = db.execute("""SELECT g.*,r.headers,r.url,b.path FROM
        (SELECT job_id,blob_sha256,MIN(id) request,MIN(finished) first,MAX(finished) last,COUNT(*) polls
         FROM requests WHERE status=200 AND error IS NULL AND parser_error IS NULL AND provider_status IS NULL
         GROUP BY job_id,blob_sha256) g JOIN requests r ON r.id=g.request JOIN blobs b ON b.sha256=g.blob_sha256
         ORDER BY g.request""").fetchall()
    forecast = defaultdict(
        lambda: dict(
            snapshots=0,
            counts=[],
            horizon=[],
            start_lead=[],
            steps=Counter(),
            models=Counter(),
            issues=set(),
            issue_ages=[],
            duplicates=0,
            examples=[],
        )
    )
    product_polls = Counter()
    metadata = defaultdict(list)
    unknown = []
    legacy_problems = []
    for index, row in enumerate(groups):
        job = jobs[row["job_id"]]
        if job["kind"].startswith("cap_"):
            continue
        try:
            import gzip

            body = gzip.decompress((archive / row["path"]).read_bytes())
            body = parse_body(
                dict(body=body, headers=json.loads(row["headers"])), 16 * 1024 * 1024
            )
            payload = (
                ET.fromstring(body)
                if job["kind"].startswith("xml_")
                else json.loads(body)
            )
            if (
                isinstance(payload, dict)
                and isinstance(payload.get("status"), int)
                and payload["status"] >= 400
                and "title" in payload
            ):
                legacy_problems.append(
                    dict(
                        request=row["request"],
                        job=row["job_id"],
                        status=payload["status"],
                        detail=payload.get("detail"),
                    )
                )
                continue
            if job["kind"] == "metadata":
                metadata[row["job_id"]].append(
                    dict(request=row["request"], first=row["first"], payload=payload)
                )
                continue
            seen = set()
            points = defaultdict(list)
            for product, sid, key, record, is_forecast, issue in records(job, payload):
                profile = profiles[(product, sid)]
                if (product, sid) not in seen:
                    profile.returned += row["polls"]
                    seen.add((product, sid))
                profile.add(
                    record,
                    key,
                    row["first"],
                    row["last"],
                    row["polls"],
                    row["request"],
                    is_forecast,
                )
                if is_forecast and epoch(record.get(key)) is not None:
                    points[(product, sid, issue)].append(
                        (epoch(record[key]), record.get("model"))
                    )
            for product in {p for p, _ in seen}:
                product_polls[product] += row["polls"]
            # Include missing stations in denominator for batch/XML observation products.
            if not seen and job["kind"] in {
                "official_observation",
                "xml_obs",
                "gott_batch_observation",
            }:
                product_polls[family(job)] += row["polls"]
            for (product, sid, issue), values in points.items():
                item = forecast[(product, sid)]
                times = [v[0] for v in values]
                item["snapshots"] += 1
                item["counts"].append(len(times))
                item["horizon"].append((max(times) - row["first"]) / 3600)
                item["start_lead"].append((min(times) - row["first"]) / 3600)
                item["steps"].update(
                    round((b - a) / 3600, 6)
                    for a, b in zip(sorted(times), sorted(times)[1:])
                )
                item["models"].update(str(v[1]) for v in values)
                item["duplicates"] += len(times) - len(set(times))
                if issue:
                    item["issues"].add(issue)
                    if epoch(issue) is not None:
                        item["issue_ages"].append((row["first"] - epoch(issue)) / 3600)
                if len(item["examples"]) < 2:
                    item["examples"].append(row["request"])
        except (ValueError, TypeError, KeyError, ET.ParseError) as error:
            unknown.append(
                dict(request=row["request"], job=row["job_id"], error=str(error))
            )
        if index % 5000 == 0:
            print(f"Parsed {index}/{len(groups)} unique job/body pairs", flush=True)
    dump(out / "metadata.json", metadata)
    fields = []
    stations = []
    revisions = []
    observations = {}
    for (product, sid), p in sorted(profiles.items()):
        is_forecast = (product, sid) in forecast
        timestamps = sorted(p.times)
        steps = [(b - a) / 60 for a, b in zip(timestamps, timestamps[1:])]
        # First record at campaign entry can be old; exclude it from arrival estimates.
        entries = sorted(p.times.values(), key=lambda v: v["first"])
        arrival = [
            (entry["first"] - stamp) / 60
            for stamp, entry in p.times.items()
            if entries and entry["first"] > entries[0]["first"]
        ]
        revised = sum(len(entry["hashes"]) > 1 for entry in p.times.values())
        stations.append(
            dict(
                product=product,
                station=sid,
                returned_poll_records=p.poll_records,
                responses_returning_station=p.returned,
                requested_responses=p.expected_responses,
                distinct_record_versions=p.rows,
                distinct_timestamps=len(timestamps),
                time_step_minutes=stats(steps),
                time_step_counts=dict(Counter(steps)),
                first_seen_age_minutes=stats(arrival) if not is_forecast else {"n": 0},
                created_minus_observation_minutes=stats(p.created_delays),
                first_seen_minus_created_minutes=stats(p.latest_created),
                revised_timestamps=revised,
                invalid_time_versions=p.time_invalid,
                naive_time_versions=p.naive,
                anomalies=p.anomalies,
                example_requests=p.examples,
                latest_source_time=datetime.fromtimestamp(
                    p.latest[1], timezone.utc
                ).isoformat()
                if p.latest
                else None,
                source_age_at_cutoff_minutes=(cutoff - p.latest[1]) / 60
                if p.latest
                else None,
            )
        )
        for field, v in sorted(p.fields.items()):
            fields.append(
                dict(
                    product=product,
                    station=sid,
                    field=field,
                    record_versions=p.rows,
                    seen=v["seen"],
                    missing=p.rows - v["seen"],
                    states=v["states"],
                    types=v["types"],
                    numeric=stats(v["numbers"]),
                    strings=dict(v["strings"].most_common(80)),
                )
            )
        for stamp, entry in p.times.items():
            if len(entry["hashes"]) > 1 and len(revisions) < 200:
                revisions.append(
                    dict(
                        product=product,
                        station=sid,
                        time=datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                        versions=len(entry["hashes"]),
                        example_request=entry["example"],
                    )
                )
        if not is_forecast:
            observations[(product, sid)] = {
                stamp: entry["core"] for stamp, entry in p.times.items()
            }
    write_csv(out / "station-products.csv", stations)
    dump(out / "station-products.json", stations)
    write_csv(out / "fields.csv", fields)
    dump(out / "fields.json", fields)
    forecasts = []
    for (product, sid), v in sorted(forecast.items()):
        forecasts.append(
            dict(
                product=product,
                station=sid,
                snapshots=v["snapshots"],
                point_counts=stats(v["counts"]),
                forecast_end_hours_after_fetch=stats(v["horizon"]),
                forecast_start_hours_after_fetch=stats(v["start_lead"]),
                step_hours=dict(v["steps"]),
                models=v["models"],
                distinct_issue_times=len(v["issues"]),
                issue_age_hours=stats(v["issue_ages"]),
                duplicate_valid_times=v["duplicates"],
                example_requests=v["examples"],
            )
        )
    dump(out / "forecasts.json", forecasts)
    write_csv(out / "forecasts.csv", forecasts)
    comparisons = {}
    for a, b in (
        ("official_10min", "gott_latest"),
        ("official_10min", "gott_details_current"),
        ("official_hour", "xml_obs_en"),
        ("gott_latest", "gott_observationStations"),
    ):
        ra = {
            (sid, t): values
            for (prod, sid), rows in observations.items()
            if prod == a
            for t, values in rows.items()
        }
        rb = {
            (sid, t): values
            for (prod, sid), rows in observations.items()
            if prod == b
            for t, values in rows.items()
        }
        comparisons[a + " vs " + b] = compare(ra, rb, CORE)
    rain = []
    for sid in sorted({s for p, s in observations if p == "gott_latest"}):
        details = {}
        for product in ("gott_details_current", "gott_details_previous"):
            for t, v in observations.get((product, sid), {}).items():
                if numeric(v["precipitation"]) is not None:
                    details[t] = numeric(v["precipitation"])
        deltas = []
        examples = []
        for t, values in observations.get(("gott_latest", sid), {}).items():
            amount = numeric(values["precipitation"])
            window = [details.get(t - i * 600) for i in range(6)]
            if amount is not None and all(v is not None for v in window):
                delta = amount - sum(window)
                deltas.append(delta)
                if len(examples) < 3:
                    examples.append(
                        dict(
                            time=datetime.fromtimestamp(t, timezone.utc).isoformat(),
                            latest=amount,
                            six_10min_values=window,
                            sum=sum(window),
                        )
                    )
        if deltas:
            rain.append(
                dict(
                    station=sid,
                    complete_windows=len(deltas),
                    exact_within_1e_6=sum(abs(v) < 1e-6 for v in deltas),
                    delta_latest_minus_sum=stats(deltas),
                    examples=examples,
                )
            )
    dump(out / "comparisons.json", comparisons)
    dump(out / "precipitation-windows.json", rain)
    dump(out / "revisions-examples.json", revisions)
    dump(
        out / "detail-availability.json",
        [
            dict(
                product=p,
                station=s,
                quarter_status_counts={
                    f"{m:02}:{status}": n for (m, status), n in counts.items()
                },
            )
            for (p, s), counts in hours.items()
        ],
    )
    dump(
        out / "cache.json",
        {
            k: dict(
                age_seconds=stats(v["age"]),
                cache_control=v["directives"],
                etag_responses=v["etags"],
            )
            for k, v in caches.items()
        },
    )
    dump(out / "analysis-errors.json", unknown)
    dump(out / "legacy-provider-errors.json", legacy_problems)
    manifest = dict(
        snapshot=str(snapshot),
        archive=str(archive),
        cutoff_utc=datetime.fromtimestamp(cutoff, timezone.utc).isoformat(),
        max_request_id=db.execute("SELECT MAX(id) FROM requests").fetchone()[0],
        request_count=db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],
        unique_job_body_pairs=len(groups),
        station_product_profiles=len(stations),
        field_profiles=len(fields),
        analysis_errors=len(unknown),
        collector_meta=meta,
        method="Field/range statistics count distinct full records per station/product. Poll counts count every request. Time-step distributions count distinct returned timestamps, not necessarily every upstream measurement. Arrival estimates exclude campaign-entry timestamps; all naive source dates are provisionally UTC. Comparisons join station ID and exact source timestamp, using latest saved revision, with no unit conversion or filling missing values.",
    )
    dump(out / "manifest.json", manifest)
    print(
        json.dumps(
            {k: v for k, v in manifest.items() if k != "collector_meta"}, indent=2
        ),
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    analyze(args.snapshot, args.archive, args.output)
