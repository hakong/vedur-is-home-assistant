"""Learn an AWS reporting interval from regularly polled, advancing reports."""

from .temperature import CURRENT_SECONDS, EXPIRE_SECONDS, numeric

STEP_SECONDS = 600
MAX_INTERVAL_SECONDS = 3600
MAX_POLL_GAP_SECONDS = 900
CONSISTENT_STEPS = 3
SCHEDULE_TTL = 24 * 3600


def valid_schedule(record, now):
    if not isinstance(record, dict):
        return False
    interval, confirmed = record.get("interval"), record.get("confirmed")
    return (
        type(interval) is int
        and EXPIRE_SECONDS <= interval <= MAX_INTERVAL_SECONDS
        and interval % STEP_SECONDS == 0
        and numeric(confirmed)
        and 0 <= now - confirmed < SCHEDULE_TTL
    )


class ObservationCadence:
    def __init__(self, saved=None, on_change=None):
        self._saved = saved
        self._on_change = on_change
        self.interval = None
        self._last_check = None
        self._last_time = None
        self._step = None
        self._count = 0

    @property
    def expiry_seconds(self):
        return max(EXPIRE_SECONDS, (self.interval or 0) + STEP_SECONDS)

    def observe(self, readings, now, monotonic):
        before = self._saved
        self._observe(readings, now, monotonic)
        if self._saved != before and self._on_change:
            self._on_change(self._saved)

    def _observe(self, readings, now, monotonic):
        stamp = max(
            (
                r.time.timestamp()
                for r in readings.values()
                if r.time and r.result == "value"
            ),
            default=None,
        )
        if (
            stamp is None
            or stamp > now
            or (self._last_time is not None and stamp < self._last_time)
        ):
            return
        if (
            self._last_check is not None
            and monotonic - self._last_check > MAX_POLL_GAP_SECONDS
        ):
            # A gap in our own evidence isn't a longer station interval.
            self.__init__(self._saved, self._on_change)
        if self._last_time is None and self._saved is not None:
            # The first live report must fit the old clock. Never infer a
            # longer interval from missed polls while HA was down.
            saved = self._saved
            self._saved = None
            if valid_schedule(saved, now):
                elapsed = stamp - saved["confirmed"]
                if elapsed >= 0 and elapsed % saved["interval"] == 0:
                    self.interval = self._step = saved["interval"]
                    self._count = CONSISTENT_STEPS
                    self._last_time = stamp
                    self._saved = saved
        if stamp == self._last_time:
            self._last_check = monotonic
            return
        if now - stamp > CURRENT_SECONDS:
            return
        step = stamp - self._last_time if self._last_time is not None else 0
        self._last_time, self._last_check = stamp, monotonic
        if not STEP_SECONDS <= step <= MAX_INTERVAL_SECONDS or step % STEP_SECONDS:
            step = None
        self._count = self._count + 1 if step == self._step else 1
        self._step = step
        self.interval = int(step) if step and self._count >= CONSISTENT_STEPS else None
        self._saved = (
            {"interval": self.interval, "confirmed": stamp}
            if self.interval and self.interval >= EXPIRE_SECONDS
            else None
        )
