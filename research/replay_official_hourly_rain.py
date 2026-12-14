"""Compare rain sources using only replies already available at each cutoff."""

import argparse
import json
import sqlite3
from bisect import bisect_right
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .audit import distribution, finite_number, read_response
from .rain_comparison import detail_total, epoch, iso

HOUR = 3600
MAX_LATEST_GAP = 6 * 60  # The archive polls every five minutes.
OFFICIAL_HOUR = "official_hour"
OFFICIAL_TEN = "official_10min"
WEBSITE_ROUTES = {1470: 1}


def number(value):
    value = finite_number(value) if type(value) in (int, float) else None
    return value if value is not None and value >= 0 else None


def official_amount(row, end, received):
    if row is None:
        return None, "no_row"
    stamp = epoch(row.get("time"))
    if stamp is None or stamp > received:
        return None, "future_or_invalid_hour"
    if stamp != end:
        return None, "different_hour"
    count = row.get("count_measurements")
    if type(count) is not int or count != 6:
        return None, "incomplete_count"
    value = number(row.get("r"))
    return (value, "amount") if value is not None else (None, "missing_amount")


def website_amount(rows, station, end):
    status, value = detail_total(rows, station, end)
    if value == 0 and not any(
        number(row.get("accumulatedPrecipitation")) is not None for row in rows
    ):
        return None, "zero_without_gauge_counter"
    return value, status


def as_of(events, cutoff):
    index = bisect_right(events, cutoff, key=lambda event: event[0])
    return events[index - 1] if index else None


def read_archive(archive, start, stop):
    latest = []
    completed, detail, ten = defaultdict(list), defaultdict(list), defaultdict(list)
    stats = Counter()
    uri = (archive / "index.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        jobs = {
            row[0]: json.loads(row[1])["station_ids"]
            for row in db.execute(
                "SELECT id,definition FROM jobs "
                "WHERE id IN (?,?) OR id GLOB 'gott_details_*'",
                (OFFICIAL_HOUR, OFFICIAL_TEN),
            )
        }
        routes = {
            ids[0] for job, ids in jobs.items() if job.startswith("gott_details_")
        }
        route_to_station = {
            WEBSITE_ROUTES.get(sid, sid): sid for sid in jobs[OFFICIAL_HOUR]
            if sid not in WEBSITE_ROUTES.values()
            and WEBSITE_ROUTES.get(sid, sid) in routes
        }
        stations = set(route_to_station.values())
        selected = [
            job for job, ids in jobs.items()
            if job in (OFFICIAL_HOUR, OFFICIAL_TEN) or ids[0] in route_to_station
        ]
        placeholders = ",".join("?" for _ in selected)
        for request in db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r "
            "LEFT JOIN blobs b ON b.sha256=r.blob_sha256 "
            f"WHERE r.job_id IN ({placeholders}) AND r.started BETWEEN ? AND ? "
            "AND r.finished <= ? ORDER BY r.finished,r.id",
            (*selected, start - HOUR, stop, stop),
        ):
            job, at, request_id = request["job_id"], request["finished"], request["id"]
            body = None
            if request["status"] == 200 and not request["truncated"] and request["path"]:
                raw = read_response(request, archive)  # A corrupt archive must fail the replay.
                try:
                    body = json.loads(raw)
                except (ValueError, UnicodeError):
                    pass
            product = job if job in (OFFICIAL_HOUR, OFFICIAL_TEN) else "website"
            stats[f"{product}:polls"] += 1
            if job.startswith("gott_details_"):
                query = parse_qs(urlsplit(request["url"]).query)
                end = epoch(query.get("hour", [None])[0])
                if end is not None and start - HOUR <= end <= at:
                    station = route_to_station[jobs[job][0]]
                    value, status = website_amount(body, station, end)
                    counter = None
                    if status in {"amount", "incomplete"}:
                        counter = next(
                            (
                                number(row.get("accumulatedPrecipitation"))
                                for row in body
                                if epoch(row.get("observationTime")) == end
                            ),
                            None,
                        )
                    detail[station, end].append((at, request_id, value, status, counter))
                continue
            indexed, duplicates = {}, set()
            if isinstance(body, list):
                for row in body:
                    sid = row.get("station") if isinstance(row, dict) else None
                    if type(sid) is int and sid in stations:
                        if sid in indexed:
                            duplicates.add(sid)
                        indexed[sid] = row
            for sid in duplicates:
                del indexed[sid]
            if job == OFFICIAL_HOUR:
                latest.append((at, request_id, indexed))
            for sid, row in indexed.items():
                end = epoch(row.get("time"))
                if end is None or end > at:
                    continue
                if job == OFFICIAL_HOUR and start <= end and end % HOUR == 0:
                    value, status = official_amount(row, end, at)
                    completed[sid, end].append((at, request_id, value, status))
                elif job == OFFICIAL_TEN:
                    ten[sid, end].append((at, request_id, number(row.get("r"))))
    return sorted(stations), latest, completed, detail, ten, stats


def compare(archive, start, stop):
    stations, latest, hourly, detail, ten, polls = read_archive(archive, start, stop)
    totals = defaultdict(Counter)
    examples = defaultdict(list)
    delays = defaultdict(list)
    differences = []
    largest = None
    for sid in stations:
        for end in range(start, stop, HOUR):
            h, w = hourly[sid, end], detail[sid, end]
            if first := next((row for row in h if row[2] is not None), None):
                delays[sid].append((first[0] - end) / 60)
                rows = [as_of(ten[sid, end - i * 600], first[0]) for i in range(6)]
                if all(row is not None and row[2] is not None for row in rows):
                    total = sum(row[2] for row in rows)
                    key = "matched" if abs(first[2] - total) <= 0.051 else "different"
                else:
                    total, key = None, "not_sampled_in_full"
                totals[sid, "official_vs_ten"][key] += 1
                if key == "different" and len(examples[key]) < 12:
                    examples[key].append([sid, iso(end), first[2], total, first[1]])
            for minute in (20, 35, 50):
                cutoff = end + minute * 60
                if cutoff > stop:
                    continue
                c = totals[sid, minute]
                c["hours"] += 1
                saved = as_of(h, cutoff)
                website = as_of(w, cutoff)
                fresh = as_of(latest, cutoff)
                if fresh and cutoff - fresh[0] <= MAX_LATEST_GAP:
                    live, why = official_amount(fresh[2].get(sid), end, fresh[0])
                else:
                    live, why = None, "no_recent_poll"
                c[f"latest:{why}"] += 1
                previous = saved[2] if saved else None
                web = website[2] if website else None
                c[f"website:{website[3] if website else 'not_sampled'}"] += 1
                if minute == 50 and website and website[4] is not None:
                    earlier = as_of(detail[sid, end - HOUR], cutoff)
                    if earlier and earlier[4] is not None:
                        change = website[4] - earlier[4]
                        if change < 0:
                            c["counter_decreased"] += 1
                        for source, reference in (
                            ("website", web), ("official", previous)
                        ):
                            if reference is not None:
                                verdict = (
                                    "agrees" if abs(change - reference) <= 0.051
                                    else "differs"
                                )
                                c[f"counter_vs_{source}:{verdict}"] += 1
                                key = f"counter_{source}_disagreement"
                                if verdict == "differs" and len(examples[key]) < 4:
                                    examples[key].append(
                                        [
                                            sid, iso(end), earlier[4], website[4],
                                            reference, earlier[1], website[1],
                                        ]
                                    )
                if previous is None:
                    continue
                c["buffered_amount"] += 1
                if web is None:
                    evidence = "gap" if website else "no_website_sample"
                    c[f"buffered_fills_{evidence}"] += 1
                    c[f"latest_fills_{evidence}"] += live is not None
                    c["buffered_fills_wet_gap"] += website is not None and previous > 0
                elif abs(previous - web) <= 0.051:
                    c["both_agree"] += 1
                else:
                    c["both_disagree"] += 1
                    if minute == 50:
                        delta = abs(previous - web)
                        differences.append(delta)
                        case = [sid, iso(end), previous, web, saved[1], website[1]]
                        if largest is None or delta > largest[0]:
                            largest = (delta, case)
                        if len(examples["website_disagreement"]) < 12:
                            examples["website_disagreement"].append(case)
    return {
        "window": [iso(start), iso(stop)],
        "polls": polls,
        "by_station": {
            sid: {
                key: values for (station, key), values in totals.items() if station == sid
            }
            for sid in stations
        },
        "first_complete_delay_minutes": {
            sid: distribution(samples) for sid, samples in delays.items()
        },
        "absolute_source_disagreements_mm_at_50": distribution(differences),
        "largest_source_disagreement": largest,
        "examples": examples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--since", required=True)
    parser.add_argument("--through", required=True)
    args = parser.parse_args()
    start, stop = epoch(args.since), epoch(args.through)
    if start is None or stop is None or start % HOUR or stop % HOUR or stop <= start:
        parser.error("Use two increasing whole-hour timestamps")
    print(json.dumps(compare(args.archive, int(start), int(stop)), indent=2))


if __name__ == "__main__":
    main()
