"""Provider-issued daily summaries, distinct from the mixed-step chart."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import fsum, isclose

from .forecast import CONDITIONS, ForecastCache, InvalidForecast, _value, valid_time

DAILY_FORECASTS = "daily_forecasts"
SOURCE = "vedur_is_daily_forecast"


@dataclass(frozen=True)
class DailyPoint:
    time: datetime
    temperature: float | None
    condition: str | None
    wind_speed: float | None
    wind_bearing: float | None
    templow: float | None = None
    precipitation: float | None = None
    humidity: float | None = None
    is_daytime: bool | None = None


@dataclass(frozen=True)
class DailyBatch:
    station_id: int
    points: tuple[DailyPoint, ...]
    snapshots: tuple[DailyPoint, ...]


def _station_hours(day, start):
    """Veður groups times after 00:00 through the following midnight."""
    hours = day.get("hourlyForecasts")
    if not isinstance(hours, list) or len(hours) > 24:
        return []
    result = []
    previous = start
    for hour in hours:
        if not isinstance(hour, dict):
            return []
        try:
            stamp = valid_time(hour.get("forecastTime"))
            if valid_time(hour.get("forecastDate")) != start:
                return []
        except InvalidForecast:
            return []
        if (
            stamp <= previous
            or stamp - start > timedelta(days=1)
            or stamp.minute
            or stamp.second
            or stamp.microsecond
        ):
            return []
        result.append((stamp, hour))
        previous = stamp
    return result


def _complete_precipitation(day, start, hours):
    """Verify the provider's total without replacing it with our own sum."""
    total = _value(day, "precipitation", 0).value
    if total is None or len(hours) < 4:
        return None
    stamps = [stamp for stamp, _ in hours]
    amounts = [_value(hour, "precipitation", 0).value for _, hour in hours]
    if None in amounts:
        return None
    gaps = [
        (b - a).total_seconds() / 3600
        for a, b in zip([start] + stamps[:-1], stamps)
    ]
    if (
        stamps[-1] - start != timedelta(days=1)
        or gaps[0] != gaps[1]
        # A lone wider step to midnight could just be missing late hours.
        or gaps[-1] != gaps[-2]
        or any(gap not in {1, 3, 6} for gap in gaps)
        or gaps != sorted(gaps)
    ):
        return None
    try:
        if not isclose(fsum(amounts), total, rel_tol=0, abs_tol=0.1):
            return None
    except OverflowError:
        return None
    # Amounts validate coverage; never substitute a calculated total.
    return total


def _point(stamp, source, temperature, icon, **fields):
    speed = _value(source, "windSpeed", 0).value
    return DailyPoint(
        time=stamp,
        temperature=temperature,
        condition=CONDITIONS.get(icon) if isinstance(icon, str) else None,
        wind_speed=speed,
        wind_bearing=_value(source, "windDirection", 0, 360).value if speed else None,
        **fields,
    )


def parse_daily_forecast(payload, station_id):
    if type(station_id) is not int or station_id <= 0:
        raise InvalidForecast("invalid_station")
    if not isinstance(payload, dict) or "error" in payload or "status" in payload:
        raise InvalidForecast("invalid_response")
    if type(payload.get("stationId")) is not int or payload["stationId"] != station_id:
        raise InvalidForecast("invalid_station")
    days = payload.get("dailyForecasts")
    if not isinstance(days, list) or len(days) > 31:
        raise InvalidForecast("invalid_response")
    points, snapshots = [], []
    for day in days:
        if not isinstance(day, dict):
            raise InvalidForecast("invalid_day")
        stamp = valid_time(day.get("forecastDate"))
        if stamp != stamp.replace(hour=0, minute=0, second=0, microsecond=0):
            raise InvalidForecast("invalid_day")
        if points and stamp <= points[-1].time:
            raise InvalidForecast("unordered_days")
        high = _value(day, "highestTemperature", -273.15).value
        low = _value(day, "lowestTemperature", -273.15).value
        if high is None or low is None or high < low:
            high = low = None
        hours = _station_hours(day, stamp)
        icons = day.get("iconsByTime")
        noon = icons.get("12") if isinstance(icons, dict) else None
        points.append(
            _point(
                stamp, day, high, noon,
                templow=low,
                precipitation=_complete_precipitation(day, stamp, hours),
            )
        )
        # These are instants, not half-day highs, lows or rain totals.
        for when, hour in hours:
            if when.hour not in (12, 0):
                continue
            temperature = _value(hour, "temperature", -273.15).value
            if temperature is not None:
                snapshots.append(
                    _point(
                        when, hour, temperature, hour.get("icon"),
                        humidity=_value(hour, "humidity", 0, 100).value,
                        is_daytime=when.hour == 12,
                    )
                )
    return DailyBatch(station_id, tuple(points), tuple(snapshots))


def daily_forecast_rows(points, *, native=False):
    rows = []
    for point in points:
        row = {"datetime": point.time.isoformat()}
        for field in (
            "temperature", "templow", "condition", "wind_speed",
            "wind_bearing", "precipitation", "humidity", "is_daytime",
        ):
            if (value := getattr(point, field)) is not None:
                key = field
                if native and field in {
                    "temperature", "templow", "wind_speed", "precipitation",
                }:
                    key = f"native_{key}"
                row[key] = value
        if len(row) > 1:
            rows.append(row)
    return rows


@dataclass(frozen=True)
class DailyView:
    status: str
    points: tuple[DailyPoint, ...]
    snapshots: tuple[DailyPoint, ...]
    last_result: str
    last_success_at: datetime | None


class DailyForecastCache(ForecastCache):
    """Share the chart cache's request sequencing and one-hour expiry policy."""

    _parse = staticmethod(parse_daily_forecast)

    def view(self, now, monotonic):
        wall = self._advance(now, monotonic)
        today = datetime.fromtimestamp(wall, UTC).date()
        points = snapshots = ()
        if self._batch is None:
            status = "waiting" if self.last_result == "not_checked" else "error"
        elif self._check_expired:
            status = "expired"
        else:
            points = tuple(p for p in self._batch.points if p.time.date() >= today)
            snapshots = tuple(p for p in self._batch.snapshots if p.time.timestamp() >= wall)
            status = "available" if self.last_result == "success" else "retained"
            if not points and not snapshots:
                status = "missing"
        return DailyView(status, points, snapshots, self.last_result, self.last_success_at)
