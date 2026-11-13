"""Executable milestone-4 policy sketch, not an HA entity or production parser."""

import math
from dataclasses import dataclass

CURRENT_SECONDS = 20 * 60
EXPIRE_SECONDS = 30 * 60
MISSING = object()
NO_DATA = {"null", "missing_field", "omitted"}


def number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


@dataclass(frozen=True)
class Sample:
    value: float
    observed_at: float


@dataclass(frozen=True)
class Presentation:
    status: str
    available: bool
    value: float | None
    observation_time: float | None
    expires_at: float | None
    latest_result: str


class TemperaturePolicy:
    """One fixed station/product/field, replayed on an advancing UTC clock."""

    def __init__(self):
        self.sample = None
        self.latest_record_time = None
        self.latest_result = "not_checked"
        self.clock = None

    def _advance(self, now):
        if not number(now) or (self.clock is not None and now < self.clock):
            raise ValueError("Replay requires a finite, nondecreasing clock")
        self.clock = now

    def receive(self, now, observed_at=None, value=MISSING, *, problem=None):
        """Times are normalized UTC seconds; HTTP/JSON parsing is out of scope."""
        self._advance(now)
        if problem is not None:
            self.latest_result = problem
            return self.view(now)
        if not number(observed_at) or observed_at > now:
            self.latest_result = "invalid_time"
            return self.view(now)
        if (
            self.latest_record_time is not None
            and observed_at < self.latest_record_time
        ):
            self.latest_result = "out_of_order"
            return self.view(now)
        self.latest_record_time = observed_at
        if value is MISSING:
            self.latest_result = "missing_field"
        elif value is None:
            self.latest_result = "null"
            # An explicit null revision of our cached sample withdraws that value.
            if self.sample is not None and self.sample.observed_at == observed_at:
                self.sample = None
        elif not number(value) or value < -273.15:
            self.latest_result = "invalid_value"
        else:
            self.sample = Sample(value, observed_at)
            self.latest_result = "value"
        return self.view(now)

    def view(self, now):
        """A timer can change presentation without any new HTTP response."""
        self._advance(now)
        if self.sample is None:
            status = (
                "missing"
                if self.latest_result in NO_DATA
                else "waiting"
                if self.latest_result == "not_checked"
                else "error"
            )
            return Presentation(
                status, status == "missing", None, None, None, self.latest_result
            )
        sample = self.sample
        age = now - sample.observed_at
        status = (
            "stale"
            if age >= EXPIRE_SECONDS
            else "retained"
            if age >= CURRENT_SECONDS or self.latest_result != "value"
            else "current"
        )
        return Presentation(
            status,
            status != "stale",
            sample.value if status != "stale" else None,
            sample.observed_at,
            sample.observed_at + EXPIRE_SECONDS,
            self.latest_result,
        )
