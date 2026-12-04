"""Learn an AWS reporting interval from regularly polled, advancing reports."""

from .temperature import CURRENT_SECONDS, EXPIRE_SECONDS

STEP_SECONDS = 600
MAX_INTERVAL_SECONDS = 3600
MAX_POLL_GAP_SECONDS = 900
CONSISTENT_STEPS = 3


class ObservationCadence:
    def __init__(self):
        self.interval = None
        self._last_check = None
        self._last_time = None
        self._step = None
        self._count = 0

    @property
    def expiry_seconds(self):
        return max(EXPIRE_SECONDS, (self.interval or 0) + STEP_SECONDS)

    def observe(self, readings, now, monotonic):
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
            self.__init__()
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
