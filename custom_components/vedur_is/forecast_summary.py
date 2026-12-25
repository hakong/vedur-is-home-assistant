"""Derive forecast summaries from cached provider points in Icelandic time."""

from bisect import bisect_left
from collections import defaultdict
from datetime import UTC, timedelta
from itertools import pairwise
from math import fsum

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
DAY_START_HOUR = 8
DAY_START = timedelta(hours=DAY_START_HOUR)
NIGHT_START = timedelta(hours=18)
DAY_LENGTH = NIGHT_START - DAY_START


def _period_start(stamp, twice_daily):
    midnight = stamp.replace(hour=0, minute=0, second=0, microsecond=0)
    if not twice_daily:
        return midnight
    if stamp < midnight + DAY_START:
        return midnight - DAY + NIGHT_START
    return midnight + (DAY_START if stamp < midnight + NIGHT_START else NIGHT_START)


def _sample_step(point, following):
    """Accept archived chart spacing, not arbitrary gaps in hourly data."""
    spacing = following.time - point.time
    if following.model == "ig":
        return point.model == "ig" and spacing == HOUR
    if following.model == "ecm-is":
        return (point.model == "ig" and spacing == 3 * HOUR) or (
            point.model == "ecm-is" and spacing in (3 * HOUR, 6 * HOUR)
        )
    return False


def _condition(spans, start, end):
    durations = defaultdict(timedelta)
    closest = {}
    midpoint = start + (end - start) / 2
    for point, left, right in spans:
        if left < end and right > start and (icon := point.condition.value):
            durations[icon] += min(right, end) - max(left, start)
            distance = abs(point.time - midpoint)
            closest[icon] = min(closest.get(icon, distance), distance)
    # Don't let a few known icons speak for a mostly unknown period.
    if 3 * sum(durations.values(), timedelta()) < 2 * (end - start):
        return None
    return min(durations, key=lambda icon: (-durations[icon], closest[icon]))


def _precipitation(by_time, start, end):
    """Use only verified preceding-hour amounts, never prorate across an edge."""
    amounts = []
    while start < end:
        stop = start + HOUR
        point = by_time.get(stop)
        if point is None:
            return None
        rain = point.precipitation
        if (
            rain.status != "value"
            or rain.value is None
            or rain.start != start
            or rain.end != stop
        ):
            return None
        amounts.append(rain.value)
        start = stop
    return fsum(amounts)


def summary_forecast_rows(points, *, now, twice_daily=False):
    """Summarize unstarted periods bounded by a complete sample sequence."""
    # ForecastCache supplies unique UTC points in order, without elapsed rows.
    times = [point.time for point in points]
    by_time = {point.time: point for point in points}
    starts = {_period_start(stamp, twice_daily) for stamp in times}
    now = now.astimezone(UTC)
    rows = []
    for start in sorted(starts):
        if start < now:
            continue
        daytime = start.hour == DAY_START_HOUR
        duration = DAY
        if twice_daily:
            duration = DAY_LENGTH if daytime else DAY - DAY_LENGTH
        end = start + duration
        first = bisect_left(times, start)
        last = bisect_left(times, end)
        if last == len(times):
            continue
        # A coarse sample before a boundary can contribute to icon weights,
        # but is not a temperature or wind sample inside that period.
        left = first if times[first] == start else first - 1
        if left < 0:
            continue
        segments = list(pairwise(points[left : last + 1]))
        if not segments or not all(_sample_step(a, b) for a, b in segments):
            continue

        row = {"datetime": start.isoformat()}
        spans = [(a, max(a.time, start), min(b.time, end)) for a, b in segments]
        if twice_daily:
            icon = _condition(spans, start, end)
        else:
            icon = _condition(spans, start + DAY_START, start + NIGHT_START)
        if icon is not None:
            row["condition"] = icon

        samples = points[first:last]
        temperatures = [point.temperature.value for point in samples]
        if len(temperatures) >= 2 and all(value is not None for value in temperatures):
            row["native_temperature"] = max(temperatures)
            row["native_templow"] = min(temperatures)
        if samples and all(point.wind_speed.value is not None for point in samples):
            strongest = max(samples, key=lambda point: point.wind_speed.value)
            row["native_wind_speed"] = strongest.wind_speed.value
            if strongest.wind_direction.value is not None:
                row["wind_bearing"] = strongest.wind_direction.value
        if (rain := _precipitation(by_time, start, end)) is not None:
            row["native_precipitation"] = rain
        if len(row) > 1:
            if twice_daily:
                row["is_daytime"] = daytime
            rows.append(row)
    return rows
