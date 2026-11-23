"""Add a bounded, matched-hour rain study to an existing campaign."""

import json
import math
import time

from .plan import WEBSITE

STATIONS = (1470, 1474, 6472, 2693)
MINUTES = (5, 15, 30)
SLOT_TOLERANCE = 180


def utc_slot(job, not_before):
    """First checkpoint on the job's UTC phase at or after the given epoch."""
    offset = job["utc_minute"] * 60 + job.get("utc_hour_phase", 0) * 3600
    interval = job.get("interval", 3600)
    return math.ceil((not_before - offset) / interval) * interval + offset


def install(archive):
    baseline = {job["id"]: job for job in archive.config["jobs"]}
    jobs = []
    for station in STATIONS:
        previous = baseline.get(f"gott_details_previous_{station}")
        if previous is None or previous["hour_offset"] != 0:
            raise ValueError(
                f"Rain timing requires an existing completed-hour job for {station}"
            )
        for minute in MINUTES:
            jobs.append(
                dict(
                    previous,
                    id=f"gott_details_plus{minute:02d}_{station}",
                    utc_minute=minute,
                )
            )

    install_jobs(archive, "rain_timing_plan", "rain_timing_enabled", jobs)


def coverage_jobs(stations, existing_ids):
    def job(name, kind, url, ids, minute, *, interval=3600, offset=None, phase=0):
        return {
            "id": name,
            "source": "gottvedur",
            "kind": kind,
            "url": WEBSITE + url,
            "interval": interval,
            "station_ids": ids,
            "body": None,
            "hour_offset": offset,
            **(
                {"utc_minute": minute, "utc_hour_phase": phase}
                if minute is not None
                else {}
            ),
        }

    jobs = [job("website_build", "website_build", "/en/vedur/athuganir/1/", [1], None)]
    for index, station in enumerate(stations):
        sid = station["station_id"]
        page_path = "/_next/data/{build_id}/en/vedur"
        jobs.append(
            job(
                f"website_forecast_page_{sid}",
                "website_forecast_page",
                f"{page_path}/spar/{sid}.json",
                [sid],
                42,
                interval=10800,
                phase=index % 3,
            )
        )
        if station["type"] == "virtual":
            continue
        for phase, minute in enumerate((7, 17, 32)):
            jobs.append(
                job(
                    f"website_observation_page_plus{minute:02d}_{sid}",
                    "website_observation_page",
                    f"{page_path}/athuganir/{sid}.json",
                    [sid],
                    minute,
                    interval=10800,
                    phase=phase,
                )
            )
        details_path = f"/api/observations/detailsByHour/?stationId={sid}"
        for label, minute, offset in (
            *((f"plus{minute:02d}", minute, 0) for minute in MINUTES),
            ("current", 48, 1),
            ("final", 22, -1),
        ):
            name = f"gott_details_{label}_{sid}"
            if name not in existing_ids:
                jobs.append(
                    job(name, "detail", details_path, [sid], minute, offset=offset)
                )
    return jobs


def install_coverage(archive):
    baseline = {job["id"] for job in archive.config["jobs"]}
    baseline.update(
        f"gott_details_plus{minute:02d}_{sid}" for sid in STATIONS for minute in MINUTES
    )
    jobs = coverage_jobs(archive.config["stations"], baseline)
    install_jobs(archive, "rain_coverage_plan", "rain_coverage_enabled", jobs)


def install_jobs(archive, key, event, jobs):
    settings = {"jobs": jobs, "maximum_lateness_seconds": SLOT_TOLERANCE}
    encoded = json.dumps(settings, sort_keys=True)
    stored = archive.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if stored:
        if stored[0] != encoded:
            raise ValueError("Rain timing plan changed: retain the frozen extension")
        return

    now = time.time()
    with archive.db:
        archive.db.execute("INSERT INTO meta VALUES (?,?)", (key, encoded))
        archive.db.executemany(
            "INSERT INTO jobs(id,definition,next_due) VALUES (?,?,?)",
            (
                (
                    job["id"],
                    json.dumps(job),
                    utc_slot(job, now) if "utc_minute" in job else now,
                )
                for job in jobs
            ),
        )
        archive.event(event, settings)
