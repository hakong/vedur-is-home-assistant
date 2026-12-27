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
    templow: float | None
    condition: str | None
    wind_speed: float | None
    wind_bearing: float | None
    precipitation: float | None


@dataclass(frozen=True)
class DailyBatch:
    station_id: int
    points: tuple[DailyPoint, ...]


def _complete_precipitation(day, start):
    """Use the supplied total only with corroborating full-day interval coverage.

    The station endpoint groups interval-end timestamps by forecastDate;
    midnight at the end of the day belongs to that day's precipitation.
    Do not infer an initial interval from a lone point or a missing interval.
    """
    total = _value(day, "precipitation", 0).value
    hours = day.get("hourlyForecasts")
    if total is None or not isinstance(hours, list) or not 4 <= len(hours) <= 24:
        return None
    end = start + timedelta(days=1)
    stamps, amounts = [], []
    for hour in hours:
        if not isinstance(hour, dict):
            return None
        try:
            stamp = valid_time(hour.get("forecastTime"))
            if valid_time(hour.get("forecastDate")) != start:
                return None
        except InvalidForecast:
            return None
        amount = _value(hour, "precipitation", 0).value
        if (
            not start < stamp <= end
            or stamp.minute
            or stamp.second
            or stamp.microsecond
            or amount is None
        ):
            return None
        stamps.append(stamp)
        amounts.append(amount)
    gaps = [
        (b - a).total_seconds() / 3600
        for a, b in zip([start] + stamps[:-1], stamps)
    ]
    if (
        stamps[-1] != end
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
    points = []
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
        speed = _value(day, "windSpeed", 0).value
        bearing = _value(day, "windDirection", 0, 360).value
        if speed is None or speed == 0:
            bearing = None
        icons = day.get("iconsByTime")
        noon = icons.get("12") if isinstance(icons, dict) else None
        condition = CONDITIONS.get(noon) if isinstance(noon, str) else None
        points.append(
            DailyPoint(
                stamp, high, low, condition, speed, bearing,
                _complete_precipitation(day, stamp),
            )
        )
    return DailyBatch(station_id, tuple(points))


def daily_forecast_rows(points, *, native=False):
    rows = []
    for point in points:
        row = {"datetime": point.time.isoformat()}
        for field in (
            "temperature", "templow", "condition", "wind_speed",
            "wind_bearing", "precipitation",
        ):
            if (value := getattr(point, field)) is not None:
                key = field
                if native and field not in {"condition", "wind_bearing"}:
                    key = f"native_{key}"
                row[key] = value
        if len(row) > 1:
            rows.append(row)
    return rows


@dataclass(frozen=True)
class DailyView:
    status: str
    points: tuple[DailyPoint, ...]
    last_result: str
    last_success_at: datetime | None


class DailyForecastCache(ForecastCache):
    """Share the chart cache's request sequencing and one-hour expiry policy."""

    _parse = staticmethod(parse_daily_forecast)

    def view(self, now, monotonic):
        wall = self._advance(now, monotonic)
        today = datetime.fromtimestamp(wall, UTC).date()
        points = (
            tuple(p for p in self._batch.points if p.time.date() >= today)
            if self._batch is not None
            else ()
        )
        if self._batch is None:
            status = "waiting" if self.last_result == "not_checked" else "error"
        elif self._check_expired:
            status = "expired"
        elif not points:
            status = "missing"
        else:
            status = "available" if self.last_result == "success" else "retained"
        return DailyView(
            status,
            points if status in {"available", "retained"} else (),
            self.last_result,
            self.last_success_at,
        )
