"""Add a bounded, matched-hour rain study to an existing campaign."""

import json
import math
import time

STATIONS = (1470, 1474, 6472, 2693)
MINUTES = (5, 15, 30)
SLOT_TOLERANCE = 180


def utc_slot(job, not_before):
    """First hourly checkpoint at or after the given UTC epoch."""
    offset = job["utc_minute"] * 60
    return math.ceil((not_before - offset) / 3600) * 3600 + offset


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

    settings = {"jobs": jobs, "maximum_lateness_seconds": SLOT_TOLERANCE}
    encoded = json.dumps(settings, sort_keys=True)
    stored = archive.db.execute(
        "SELECT value FROM meta WHERE key='rain_timing_plan'"
    ).fetchone()
    if stored:
        if stored[0] != encoded:
            raise ValueError("Rain timing plan changed: retain the frozen extension")
        return

    now = time.time()
    with archive.db:
        archive.db.execute("INSERT INTO meta VALUES ('rain_timing_plan',?)", (encoded,))
        archive.db.executemany(
            "INSERT INTO jobs(id,definition,next_due) VALUES (?,?,?)",
            ((job["id"], json.dumps(job), utc_slot(job, now)) for job in jobs),
        )
        archive.event("rain_timing_enabled", settings)
