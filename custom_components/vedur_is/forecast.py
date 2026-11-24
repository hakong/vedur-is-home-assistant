"""Forecast points in Celsius, percent, hPa, m/s, degrees and interval mm."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise

from .temperature import numeric

# Keep the product key stable: it is also used in HA registry IDs.
SOURCE = "gottvedur_highchart"
CACHE_SECONDS = 4 * 60 * 60
CHECK_SECONDS = 60 * 60
NEAR_TERM_SECONDS = 60 * 60 + 120
MAX_ROWS = 2000
MAX_REFERENCE_POINTS = 2 * MAX_ROWS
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

    def meaning(self):
        """Validated point values; precipitation is compared separately by interval."""
        return (
            self.model,
            *(
                getattr(self, key).value
                for key in (
                    "temperature",
                    "dew_point",
                    "humidity",
                    "pressure",
                    "wind_speed",
                    "wind_direction",
                    "condition",
                )
            ),
        )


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

    @property
    def hourly_points(self):
        """Stop at the first non-hourly gap; do not fill or resample later points."""
        return hourly_prefix(self.points)


def hourly_prefix(points):
    """The publishable sequence, shared by the view and its content-age check."""
    if not points:
        return ()
    result = [points[0]]
    for first, second in pairwise(points):
        if (second.time - first.time).total_seconds() != 3600:
            break
        result.append(second)
    return tuple(result)


class ForecastCache:
    """Station-local hourly-content lease, not known model/run freshness.

    Allocate increasing request IDs when requests START, including failures.
    Late completions cannot replace newer results. No persistence/HA scheduling
    here: a future coordinator must expire entities independently of fetching.
    """

    def __init__(self, station_id, *, content_max_age=CACHE_SECONDS):
        if type(station_id) is not int or station_id <= 0:
            raise ValueError("invalid_station")
        if not numeric(content_max_age) or content_max_age <= 0:
            raise ValueError("positive finite content limit required")
        self.station_id = station_id
        self._content_max_age = content_max_age
        self._reference = {}
        self._effective_now = None
        self._monotonic = None
        self._deadline = None
        self._mono_deadline = None
        self._expired = False
        self.content_changed_at = None
        self.discard_response()

    def discard_response(self):
        """A new owner needs a fresh check, but cannot refresh old content."""
        self._batch = None
        self._request_id = -1
        self._check_deadline = self._check_mono_deadline = None
        self._check_expired = False
        self.last_checked_at = self.last_success_at = None
        self.last_result = "not_checked"

    def _advance(self, now, monotonic):
        if now.tzinfo is None or not numeric(monotonic):
            raise ValueError("aware time and finite monotonic clock required")
        if self._monotonic is not None and monotonic < self._monotonic:
            raise ValueError("monotonic clock moved backwards")
        wall = now.timestamp()
        if self._effective_now is not None:
            wall = max(wall, self._effective_now + monotonic - self._monotonic)
        self._effective_now, self._monotonic = wall, monotonic
        if self._deadline is not None:
            self._expired |= wall >= self._deadline or monotonic >= self._mono_deadline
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
        future_points = tuple(
            point
            for point in batch.points
            if point.time.timestamp() >= self._effective_now
        )
        # A missing point disappears from the view but stays in the comparison
        # baseline until its valid time passes. Its identical return is not new.
        reference = {
            stamp: value
            for stamp, value in self._reference.items()
            if stamp.timestamp() >= self._effective_now
        }
        hourly = {point.time for point in hourly_prefix(future_points)}
        changed = False
        for point in future_points:
            meaning = point.meaning()
            previous = reference.get(point.time)
            rain = point.precipitation
            interval = (rain.start, rain.value) if rain.start is not None else None
            previous_interval = previous[1] if previous is not None else None
            if point.time in hourly and (
                previous is None
                or previous[0] != meaning
                or (
                    interval is not None
                    and previous_interval is not None
                    and interval[0] == previous_interval[0]
                    and interval[1] != previous_interval[1]
                )
            ):
                changed = True
            # Dropping or regaining a predecessor alone doesn't revise an amount.
            reference[point.time] = (meaning, interval or previous_interval)
        if len(reference) > MAX_REFERENCE_POINTS:
            self.last_result = "reference_capacity"
            return

        self.last_success_at = now.astimezone(UTC)
        self._check_deadline = self._effective_now + CHECK_SECONDS
        self._check_mono_deadline = monotonic + CHECK_SECONDS
        self._check_expired = False
        if changed:
            self.content_changed_at = now.astimezone(UTC)
            self._deadline = self._effective_now + self._content_max_age
            self._mono_deadline = monotonic + self._content_max_age
            self._expired = False
        self._reference = reference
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
        if self._expired and self._batch is not None and self._batch.points:
            expiry_reason = "content_unchanged"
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
        return ForecastView(
            status,
            points if status in {"available", "retained"} else (),
            self.last_result,
            self.last_checked_at,
            self.last_success_at,
            self.content_changed_at,
            expiry_reason,
        )
