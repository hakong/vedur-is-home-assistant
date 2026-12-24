"""Forecast points in Celsius, percent, hPa, m/s, degrees and interval mm."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from math import fsum

from .temperature import numeric

# Keep the product key stable: it is also used in HA registry IDs.
SOURCE = "gottvedur_highchart"
DISPLAY_SOURCE = "vedur_is_forecast"
CHECK_SECONDS = 60 * 60
NEAR_TERM_SECONDS = 60 * 60 + 120
CONDITION_WINDOW_SECONDS = 60 * 60
MAX_ROWS = 2000
# Explicit website icons, including codes restored from the issue #5 fix.
CONDITIONS = {
    "ClearSky": "sunny",
    "ClearSkyNight": "clear-night",
    "PartlyCloudy": "partlycloudy",
    "PartlyCloudyNight": "partlycloudy",
    "Cloudy": "cloudy",
    "CloudyNight": "cloudy",
    "Overcast": "cloudy",
    "LightRain": "rainy",
    "Rain": "rainy",
    "LightRainShowers": "rainy",
    "LightRainShowersNight": "rainy",
    "RainShowers": "rainy",
    "RainShowersNight": "rainy",
    "LightSleet": "snowy-rainy",
    "Sleet": "snowy-rainy",
    "SleetShowers": "snowy-rainy",
    "SleetShowersNight": "snowy-rainy",
    "LightSnow": "snowy",
    "Snow": "snowy",
    "SnowShowers": "snowy",
    "SnowShowersNight": "snowy",
    "Storm": "windy",
    "DustDevil": "exceptional",
    "DustStorm": "exceptional",
    "BlowingSnow": "snowy",
    "Fog": "fog",
    "FogDrizzle": "fog",
    "FogMist": "fog",
    "LightDrizzle": "rainy",
    "Drizzle": "rainy",
    "FreezingRain": "rainy",
    "Hail": "hail",
    "HailNight": "hail",
    "LightThunder": "lightning",
    "Thunder": "lightning",
}


class InvalidForecast(ValueError):
    """Response identity/structure cannot safely be interpreted."""


def valid_time(raw):
    """Use the reviewed UTC convention only for offset-free full timestamps."""
    try:
        if not isinstance(raw, str) or len(raw) < 19 or raw[10] != "T":
            raise ValueError
        result = datetime.fromisoformat(raw)
        return (
            result.replace(tzinfo=UTC) if result.tzinfo is None else result
        ).astimezone(UTC)
    except (ValueError, OverflowError) as err:
        raise InvalidForecast("invalid_time") from err


@dataclass(frozen=True)
class ForecastValue:
    value: float | str | None
    status: str
    raw: float | str | bool | None = None


@dataclass(frozen=True)
class ForecastPrecipitation:
    """Forecast amount in mm, with an explicitly admitted preceding interval."""

    value: float | None
    start: datetime | None
    end: datetime
    status: str
    value_status: str
    raw: float | None = None


def _value(row, key, low=None, high=None):
    if key not in row:
        return ForecastValue(None, "missing")
    raw = row[key]
    if raw is None:
        return ForecastValue(None, "null")
    if not numeric(raw):
        return ForecastValue(None, "invalid")
    if (low is not None and raw < low) or (high is not None and raw > high):
        return ForecastValue(None, "out_of_range", raw)
    return ForecastValue(raw, "value", raw)


@dataclass(frozen=True)
class ForecastPoint:
    time: datetime
    raw_time: str
    model: str
    temperature: ForecastValue
    dew_point: ForecastValue
    humidity: ForecastValue
    pressure: ForecastValue
    wind_speed: ForecastValue
    wind_direction: ForecastValue
    condition: ForecastValue
    precipitation: ForecastPrecipitation


def _precipitation(row, stamp, previous):
    reading = _value(row, "precipitation", 0)
    # The provider's interval labels and daily sums support amounts, not rates.
    # Only adjacent whole-hour IG points are admitted. No first-point assumption,
    # missing-hour expansion, cross-model interval or inferred ECM step schedule.
    if previous is None:
        reason = "no_previous_point"
    elif row.get("model") != "ig" or previous.model != "ig":
        reason = "unverified_model_period"
    elif (
        (stamp - previous.time).total_seconds() != 3600
        or stamp.minute
        or stamp.second
        or stamp.microsecond
    ):
        reason = "unverified_period"
    else:
        return ForecastPrecipitation(
            reading.value,
            previous.time,
            stamp,
            reading.status,
            reading.status,
            reading.raw,
        )
    return ForecastPrecipitation(None, None, stamp, reason, reading.status, reading.raw)


def _point(row, stamp, previous):
    model = row.get("model")
    if not isinstance(model, str) or not model.strip() or len(model) > 120:
        raise InvalidForecast("invalid_model")
    speed = _value(row, "windSpeed", 0)
    direction = _value(row, "windDirection", 0, 360)
    if direction.value is not None and (speed.value is None or speed.value == 0):
        direction = ForecastValue(None, "direction_without_wind", direction.raw)
    raw_icon = row.get("icon")
    if "icon" not in row:
        condition = ForecastValue(None, "missing")
    elif raw_icon is None:
        condition = ForecastValue(None, "null")
    elif not isinstance(raw_icon, str) or len(raw_icon) > 120:
        condition = ForecastValue(None, "invalid")
    else:
        condition = ForecastValue(
            CONDITIONS.get(raw_icon),
            "value" if raw_icon in CONDITIONS else "unmapped",
            raw_icon,
        )
    return ForecastPoint(
        stamp,
        row["time"],
        model,
        _value(row, "temperature", -273.15),
        _value(row, "dewPoint", -273.15),
        _value(row, "humidity", 0, 100),
        _value(row, "pressure", 1),
        speed,
        direction,
        condition,
        _precipitation(row, stamp, previous),
    )


@dataclass(frozen=True)
class ForecastBatch:
    # Identity comes from the request, not from a station echo in the response.
    station_id: int
    points: tuple[ForecastPoint, ...]
    identical_duplicates: int
    source: str = SOURCE


def parse_forecast(payload, station_id):
    """Atomic structure validation, independent numeric/condition missingness."""
    if type(station_id) is not int or station_id <= 0:
        raise InvalidForecast("invalid_station")
    if not isinstance(payload, dict) or any(
        not isinstance(payload.get(key), list) for key in ("today", "nextDays")
    ):
        raise InvalidForecast("invalid_response")
    if "error" in payload or "status" in payload:
        raise InvalidForecast("provider_status_envelope")
    if sum(len(payload[key]) for key in ("today", "nextDays")) > MAX_ROWS:
        raise InvalidForecast("too_many_points")
    rows, signatures, duplicates = {}, {}, 0
    for key in ("today", "nextDays"):
        previous = None
        for row in payload[key]:
            if not isinstance(row, dict):
                raise InvalidForecast("invalid_point")
            stamp = valid_time(row.get("time"))
            if previous is not None and stamp < previous:
                raise InvalidForecast("unordered_points")
            previous = stamp
            try:
                # Full row comparison catches conflicts even in deferred fields.
                signature = json.dumps(row, sort_keys=True)
            except (TypeError, ValueError) as err:
                raise InvalidForecast("invalid_point") from err
            if stamp in signatures:
                if signature != signatures[stamp]:
                    raise InvalidForecast("conflicting_time")
                duplicates += 1
            else:
                rows[stamp] = row
                signatures[stamp] = signature
    points = []
    for stamp in sorted(rows):
        points.append(_point(rows[stamp], stamp, points[-1] if points else None))
    return ForecastBatch(station_id, tuple(points), duplicates)


@dataclass(frozen=True)
class ForecastView:
    status: str
    points: tuple[ForecastPoint, ...]
    last_result: str
    last_checked_at: datetime | None
    last_success_at: datetime | None
    content_changed_at: datetime | None
    expiry_reason: str | None
    # The source supplies no model issue timestamp, even after a successful fetch.
    model_issue_time: None = None
    condition_point: ForecastPoint | None = None


def forecast_rows(points, *, native=False):
    rows = []
    for point in points:
        row = {"datetime": point.time.isoformat()}
        for field, key in (
            ("temperature", "temperature"),
            ("dew_point", "dew_point"),
            ("humidity", "humidity"),
            ("pressure", "pressure"),
            ("wind_speed", "wind_speed"),
            ("wind_direction", "wind_bearing"),
            ("condition", "condition"),
            ("precipitation", "precipitation"),
        ):
            if (value := getattr(point, field).value) is not None:
                if native and key not in {"humidity", "wind_bearing", "condition"}:
                    key = f"native_{key}"
                row[key] = value
        rows.append(row)
    return rows


DAILY_MAX_GAP = timedelta(hours=6)
DAILY_CONDITION_PRIORITY = (
    "exceptional",
    "lightning",
    "hail",
    "snowy-rainy",
    "snowy",
    "rainy",
    "windy",
    "fog",
    "cloudy",
    "partlycloudy",
    "sunny",
)


def _daily_precipitation(points_by_time, start, end):
    """Sum only a complete day of verified preceding-hour amounts."""
    amounts = []
    cursor = start
    while cursor < end:
        following = cursor + timedelta(hours=1)
        point = points_by_time.get(following)
        if point is None:
            return None
        rain = point.precipitation
        if (
            rain.status != "value"
            or rain.value is None
            or rain.start != cursor
            or rain.end != following
        ):
            return None
        amounts.append(rain.value)
        cursor = following
    return fsum(amounts)


def daily_forecast_rows(points, *, now, native=False):
    """Derive future Icelandic UTC days from the actual forecast valid times.

    These are sampled extrema, not provider-issued daily extremes. Do not
    interpolate temperatures or create precipitation for uncertain intervals.
    """
    today = now.astimezone(UTC).date()
    by_day = {}
    points_by_time = {point.time: point for point in points}
    for point in sorted(points_by_time.values(), key=lambda item: item.time):
        day = point.time.astimezone(UTC).date()
        if day > today:
            by_day.setdefault(day, []).append(point)

    rows = []
    for day, samples in by_day.items():
        start = datetime.combine(day, time.min, UTC)
        end = start + timedelta(days=1)
        # The later model reports only every 3 or 6 hours. Accept those
        # cadences without pretending missing or truncated days are complete.
        if (
            len(samples) < 4
            or samples[0].time - start >= DAILY_MAX_GAP
            or end - samples[-1].time > DAILY_MAX_GAP
            or any(
                b.time - a.time > DAILY_MAX_GAP
                for a, b in zip(samples, samples[1:])
            )
        ):
            continue

        row = {"datetime": start.isoformat()}
        prefix = "native_" if native else ""
        temperatures = [p.temperature.value for p in samples]
        # A missing temperature might be the actual sampled maximum/minimum.
        if all(value is not None for value in temperatures):
            row[f"{prefix}temperature"] = max(temperatures)
            row[f"{prefix}templow"] = min(temperatures)

        durations = [
            (next_time - point.time).total_seconds()
            for point, next_time in zip(
                samples, [p.time for p in samples[1:]] + [end]
            )
        ]
        condition_durations = {}
        for point, duration in zip(samples, durations):
            if (condition := point.condition.value) is not None:
                # A daily icon represents the whole day rather than darkness.
                condition = "sunny" if condition == "clear-night" else condition
                condition_durations[condition] = (
                    condition_durations.get(condition, 0) + duration
                )
        if condition_durations:
            priority = {
                condition: index
                for index, condition in enumerate(DAILY_CONDITION_PRIORITY)
            }
            row["condition"] = min(
                condition_durations,
                key=lambda condition: (
                    -condition_durations[condition],
                    priority.get(condition, len(priority)),
                    condition,
                ),
            )

        wind = [p.wind_speed.value for p in samples]
        if all(value is not None for value in wind):
            row[f"{prefix}wind_speed"] = round(
                fsum(value * duration for value, duration in zip(wind, durations))
                / fsum(durations),
                1,
            )

        if (rain := _daily_precipitation(points_by_time, start, end)) is not None:
            row[f"{prefix}precipitation"] = rain
        if len(row) > 1:
            rows.append(row)
    return rows


def _closest_condition(points, wall):
    point = min(
        (p for p in points if p.condition.value is not None),
        key=lambda p: (abs(p.time.timestamp() - wall), p.time),
        default=None,
    )
    if (
        point is not None
        and abs(point.time.timestamp() - wall) <= CONDITION_WINDOW_SECONDS
    ):
        return point
    return None


class ForecastCache:
    """Expire on unsuccessful delivery and elapsed valid times, not repeated values."""

    def __init__(self, station_id):
        if type(station_id) is not int or station_id <= 0:
            raise ValueError("invalid_station")
        self.station_id = station_id
        self._effective_now = None
        self._monotonic = None
        self.content_changed_at = None
        self._batch = None
        self._request_id = -1
        self._check_deadline = self._check_mono_deadline = None
        self._check_expired = False
        self.last_checked_at = self.last_success_at = None
        self.last_result = "not_checked"

    @property
    def next_request_id(self):
        return self._request_id + 1

    def _advance(self, now, monotonic):
        if now.tzinfo is None or not numeric(monotonic):
            raise ValueError("aware time and finite monotonic clock required")
        if self._monotonic is not None and monotonic < self._monotonic:
            raise ValueError("monotonic clock moved backwards")
        wall = now.timestamp()
        if self._effective_now is not None:
            wall = max(wall, self._effective_now + monotonic - self._monotonic)
        self._effective_now, self._monotonic = wall, monotonic
        if self._check_deadline is not None:
            self._check_expired |= (
                wall >= self._check_deadline or monotonic >= self._check_mono_deadline
            )
        return wall

    def _attempt(self, request_id, now, monotonic):
        self._advance(now, monotonic)
        if type(request_id) is not int or request_id < 0:
            raise ValueError("nonnegative request sequence required")
        if request_id <= self._request_id:
            return False
        self._request_id = request_id
        self.last_checked_at = now.astimezone(UTC)
        return True

    def update(self, payload, *, request_id, now, monotonic):
        if not self._attempt(request_id, now, monotonic):
            return
        try:
            batch = parse_forecast(payload, self.station_id)
        except InvalidForecast as err:
            self.last_result = str(err)
            return
        self.last_success_at = now.astimezone(UTC)
        self._check_deadline = self._effective_now + CHECK_SECONDS
        self._check_mono_deadline = monotonic + CHECK_SECONDS
        self._check_expired = False
        if batch != self._batch:
            self.content_changed_at = now.astimezone(UTC)
        self._batch = batch
        self.last_result = "success" if batch.points else "empty"

    def fail(self, reason, *, request_id, now, monotonic):
        if self._attempt(request_id, now, monotonic):
            self.last_result = reason

    def view(self, now, monotonic):
        wall = self._advance(now, monotonic)
        points = (
            ()
            if self._batch is None
            else tuple(p for p in self._batch.points if p.time.timestamp() >= wall)
        )
        expiry_reason = None
        if self._check_expired:
            expiry_reason = "check_overdue"
        if self._batch is None:
            status = "waiting" if self.last_result == "not_checked" else "error"
        elif expiry_reason is not None:
            status = "expired"
        elif not self._batch.points:
            status = "missing"
        elif not points or points[0].time.timestamp() - wall > NEAR_TERM_SECONDS:
            status = "near_term_gap"
        else:
            status = "available" if self.last_result == "success" else "retained"
        usable = status in {"available", "retained"}
        return ForecastView(
            status,
            points if usable else (),
            self.last_result,
            self.last_checked_at,
            self.last_success_at,
            self.content_changed_at,
            expiry_reason,
            condition_point=(
                _closest_condition(self._batch.points, wall) if usable else None
            ),
        )
