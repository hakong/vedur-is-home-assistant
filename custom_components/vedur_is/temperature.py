"""Processed basic measurements and per-field age; no HA/transport dependencies."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime

CURRENT_SECONDS = 1200
EXPIRE_SECONDS = 1800
FUTURE_TOLERANCE_SECONDS = 120


class InvalidResponse(ValueError):
    """The response cannot safely identify a measurement."""


def numeric(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


@dataclass(frozen=True)
class Reading:
    time: datetime | None
    value: float | None
    result: str
    raw_value: float | None = None
    quality_flags: tuple[str, ...] = ()
    source_context: tuple[tuple[str, object], ...] = ()


def parse_temperature(payload, station_id):
    return parse_observations(payload, station_id)["temperature"]


FIELDS = {
    "temperature": "t",
    "humidity": "rh",
    "dew_point": "td",
    "wind_speed": "f",
    "wind_gust": "fg",
    "wind_direction": "d",
    "sea_level_pressure": "p",
    "station_pressure": "ps",
}
COMPASS_TEXT = frozenset(
    {
        "N",
        "NNE",
        "NE",
        "ENE",
        "E",
        "ESE",
        "SE",
        "SSE",
        "S",
        "SSW",
        "SW",
        "WSW",
        "W",
        "WNW",
        "NW",
        "NNW",
    }
)


def _direction(row, stamp):
    """A bearing needs usable wind in this row, never a retained speed."""
    value, speed, text = row.get("d"), row.get("f"), row.get("d_txt")
    context = (
        ("raw_direction", value if numeric(value) else None),
        ("raw_direction_text", text[:120] if isinstance(text, str) else None),
        ("same_row_wind_speed_m_s", speed if numeric(speed) else None),
    )
    flags = []
    if not numeric(speed) or speed < 0:
        flags.append("direction_without_valid_mean")
    elif speed == 0:
        flags.append("direction_with_zero_mean")
    if numeric(value):
        if value == 0:
            flags.append("ambiguous_zero_direction")
        elif not 0 < value <= 360:
            flags.append("direction_outside_range")
    elif value is not None:
        flags.append("invalid_direction_value")
    if text is not None:
        if text == "Calm":
            flags.append("provider_direction_calm")
        elif not isinstance(text, str) or text not in COMPASS_TEXT:
            flags.append("unrecognised_direction_text")
    if flags:
        return Reading(
            stamp,
            None,
            "quality_rejected",
            value if numeric(value) else None,
            tuple(flags),
            context,
        )
    if value is None:
        return Reading(
            stamp,
            None,
            "null" if "d" in row else "missing_field",
            source_context=context,
        )
    return Reading(stamp, value, "value", source_context=context)


def station_row(payload, station_id):
    """Return the exact station row, never a guessed match or a duplicate."""
    if not isinstance(payload, list) or any(
        not isinstance(row, dict) or type(row.get("station")) is not int
        for row in payload
    ):
        raise InvalidResponse("invalid_response")
    rows = [row for row in payload if row["station"] == station_id]
    if not rows:
        return None
    if len(rows) != 1:
        raise InvalidResponse("duplicate_station")
    return rows[0]


def observation_time(raw_time):
    try:
        # fromisoformat also accepts date-only strings: not valid observations.
        if not isinstance(raw_time, str) or len(raw_time) < 19 or raw_time[10] != "T":
            raise ValueError
        stamp = datetime.fromisoformat(raw_time)
        stamp = stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp
        return stamp.astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def parse_observations(payload, station_id):
    """Keep absence separate from invalid data; station identity is mandatory."""
    row = station_row(payload, station_id)
    if row is None:
        return {field: Reading(None, None, "omitted") for field in FIELDS}
    stamp = observation_time(row.get("time"))
    if stamp is None:
        return {field: Reading(None, None, "invalid_time") for field in FIELDS}
    return {field: _field(row, stamp, key) for field, key in FIELDS.items()}


def _field(row, stamp, key):
    if key == "d":
        return _direction(row, stamp)
    if key not in row:
        return Reading(stamp, None, "missing_field")
    value = row[key]
    if value is None:
        return Reading(stamp, None, "null")
    if not numeric(value):
        return Reading(stamp, None, "invalid_value")
    if key == "rh" and not 0 <= value <= 100:
        return Reading(
            stamp, None, "quality_rejected", value, ("humidity_outside_nominal_range",)
        )
    if key in {"t", "td"} and value < -273.15:
        return Reading(stamp, None, "invalid_value")
    if key in {"f", "fg"} and value < 0:
        return Reading(stamp, None, "quality_rejected", value, ("negative_wind",))
    if key in {"p", "ps"} and value <= 0:
        return Reading(
            stamp, None, "quality_rejected", value, ("non_positive_pressure",)
        )
    flags = ()
    if key == "td" and numeric(row.get("t")) and -273.15 <= row["t"] < value:
        flags = ("dew_point_above_temperature",)
    if (
        key in {"f", "fg"}
        and all(numeric(row.get(k)) for k in ("f", "fg"))
        and 0 <= row["fg"] < row["f"]
    ):
        flags = ("gust_below_mean",)
    return Reading(stamp, value, "value", quality_flags=flags)


@dataclass
class Sample:
    time: datetime
    value: float
    current_at: float
    expires_at: float
    current_deadline: float
    expiry_deadline: float
    timestamp_ahead_seconds: float
    retained_by_age: bool = False
    expired: bool = False
    quality_flags: tuple[str, ...] = ()
    source_context: tuple[tuple[str, object], ...] = ()


class MeasurementState:
    """Retain a single measurement, never borrow the timestamp of a newer row."""

    def __init__(
        self, *, current_seconds=CURRENT_SECONDS, expire_seconds=EXPIRE_SECONDS
    ):
        self._current_seconds = current_seconds
        self._expire_seconds = expire_seconds
        self.sample: Sample | None = None
        self.latest_time: datetime | None = None
        self.latest_result = "not_checked"
        self.rejected: Reading | None = None
        self._limits = None
        self._retained_through: datetime | None = None
        self._expired_through: datetime | None = None

    def discard_response(self):
        """Drop reported values, but keep time bounds for an identical reread."""
        self.sample = self.rejected = None
        self.latest_result = "not_checked"

    def fail(self, reason):
        self.latest_result = reason

    def accept(self, reading, now, monotonic):
        self.status(now, monotonic)
        stamp = reading.time
        if stamp is None:
            self.fail(reading.result)
            return
        ahead = stamp.timestamp() - now
        if ahead > FUTURE_TOLERANCE_SECONDS:
            self.fail("future_time")
            return
        if self.latest_time is not None and stamp < self.latest_time:
            self.fail("out_of_order")
            return
        if stamp != self.latest_time:
            # A slightly future timestamp is preserved, but buys no extra lifetime.
            base = min(now, stamp.timestamp())
            self._limits = (
                base + self._current_seconds,
                base + self._expire_seconds,
                monotonic + self._current_seconds - (now - base),
                monotonic + self._expire_seconds - (now - base),
                max(0, ahead),
            )
            self.latest_time = stamp
        self.latest_result = reading.result
        self.rejected = reading if reading.result == "quality_rejected" else None
        if reading.result == "value":
            if self.sample is not None and stamp == self.sample.time:
                self.sample.value = reading.value
            else:
                self.sample = Sample(stamp, reading.value, *self._limits)
            self.sample.quality_flags = reading.quality_flags
            self.sample.source_context = reading.source_context
        elif reading.result == "quality_rejected":
            # An explicit quality rejection supersedes an older nominal value.
            self.sample = None
        elif reading.result == "null" and self.sample and stamp == self.sample.time:
            self.sample = None

    def status(self, now, monotonic):
        # Withdrawal must not erase age already observed for this timestamp.
        if self._limits is not None:
            current, expires, current_mono, expires_mono, _ = self._limits
            if now >= current or monotonic >= current_mono:
                self._retained_through = self.latest_time
            if now >= expires or monotonic >= expires_mono:
                self._expired_through = self.latest_time
        if self.sample is None:
            if self.rejected is not None:
                return "quality_rejected"
            if self.latest_result == "not_checked":
                return "waiting"
            if self.latest_result in {"null", "missing_field", "omitted"}:
                return "missing"
            return "error"
        sample = self.sample
        sample.expired |= (
            now >= sample.expires_at
            or monotonic >= sample.expiry_deadline
            or (
                self._expired_through is not None
                and sample.time <= self._expired_through
            )
        )
        sample.retained_by_age |= (
            now >= sample.current_at
            or monotonic >= sample.current_deadline
            or (
                self._retained_through is not None
                and sample.time <= self._retained_through
            )
        )
        if sample.expired:
            return "stale"
        if sample.retained_by_age or self.latest_result != "value":
            return "retained"
        return "current"

    def next_transition(self, now, monotonic):
        status = self.status(now, monotonic)
        if self.sample is None or status == "stale":
            return None
        sample = self.sample
        waits = [sample.expires_at - now, sample.expiry_deadline - monotonic]
        if not sample.retained_by_age:
            waits += [sample.current_at - now, sample.current_deadline - monotonic]
        return max(0, min(waits))
