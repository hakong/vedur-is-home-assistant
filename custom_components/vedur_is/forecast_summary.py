"""Vedur station days and exact noon/midnight forecasts, in Icelandic time."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta

from .forecast import CONDITIONS, InvalidForecast, valid_time
from .temperature import numeric

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


@dataclass
class StationOutlook:
    daily: dict[datetime, dict] = field(default_factory=dict)
    snapshots: dict[datetime, dict] = field(default_factory=dict)

    def rows(self, now, *, twice_daily):
        now = now.astimezone(UTC)
        source = self.snapshots if twice_daily else self.daily
        cutoff = now if twice_daily else datetime.combine(now.date(), time(), UTC)
        return [
            {"datetime": stamp.isoformat(), **values}
            for stamp, values in source.items()
            if stamp >= cutoff
        ]


def _condition_and_wind(source, icon):
    row = {}
    if isinstance(icon, str) and icon in CONDITIONS:
        row["condition"] = CONDITIONS[icon]
    speed, bearing = source.get("windSpeed"), source.get("windDirection")
    if numeric(speed) and speed >= 0:
        row["native_wind_speed"] = speed
        if speed and numeric(bearing) and 0 <= bearing <= 360:
            row["wind_bearing"] = bearing
    return row


def _complete_rain_day(start, points):
    # Amounts end at the point time. The last point is next midnight.
    # Vedur widens the step as the horizon grows; a gap then a return to
    # shorter steps is not evidence of a complete day.
    previous, step = start, HOUR
    for stamp, point in points.items():
        interval = stamp - previous
        amount = point.get("precipitation")
        if (
            interval not in (HOUR, 3 * HOUR, 6 * HOUR)
            or interval < step
            or not numeric(amount)
            or amount < 0
        ):
            return False
        previous, step = stamp, interval
    return previous - start == DAY


def _points(day, start):
    rows = day.get("hourlyForecasts")
    if not isinstance(rows, list) or len(rows) > 24:
        raise InvalidForecast("invalid_station_points")
    points = {}
    previous = start
    for point in rows:
        if not isinstance(point, dict):
            raise InvalidForecast("invalid_station_point")
        stamp = valid_time(point.get("forecastTime"))
        if stamp <= previous or stamp - start > DAY or (stamp - start) % HOUR:
            raise InvalidForecast("invalid_station_time")
        points[stamp] = point
        previous = stamp
    return points


def parse_station_forecast(payload, station_id):
    """Use provider fields, never calculate a replacement for a missing value."""
    if (
        not isinstance(payload, dict)
        or type(payload.get("stationId")) is not int
        or payload["stationId"] != station_id
        or "error" in payload
        or "status" in payload
        or not isinstance(days := payload.get("dailyForecasts"), list)
    ):
        raise InvalidForecast("invalid_station_forecast")

    outlook = StationOutlook()
    previous = None
    for day in days:
        if not isinstance(day, dict):
            raise InvalidForecast("invalid_day")
        start = valid_time(day.get("forecastDate"))
        if start.time() != time() or (previous is not None and start <= previous):
            raise InvalidForecast("invalid_day_time")
        previous = start
        points = _points(day, start)
        icons = day.get("iconsByTime")
        noon = icons.get("12") if isinstance(icons, dict) else None
        high, low = day.get("highestTemperature"), day.get("lowestTemperature")
        if points and numeric(high) and numeric(low) and -273.15 <= low <= high:
            row = _condition_and_wind(day, noon)
            row.update(native_temperature=high, native_templow=low)
            rain = day.get("precipitation")
            if numeric(rain) and rain >= 0 and _complete_rain_day(start, points):
                row["native_precipitation"] = rain
            outlook.daily[start] = row

        # These are instants, not half-day highs, lows or rain totals.
        for stamp, point in points.items():
            if stamp.hour not in (12, 0):
                continue
            temperature = point.get("temperature")
            if not numeric(temperature) or temperature < -273.15:
                continue
            row = _condition_and_wind(point, point.get("icon"))
            row.update(native_temperature=temperature, is_daytime=stamp.hour == 12)
            humidity = point.get("humidity")
            if numeric(humidity) and 0 <= humidity <= 100:
                row["humidity"] = humidity
            outlook.snapshots[stamp] = row
    return outlook
