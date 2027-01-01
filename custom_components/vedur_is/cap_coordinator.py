"""Independent CAP polling and clock-driven onset/expiry, never an all-clear on error."""

import asyncio
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime

from homeassistant.const import EVENT_HOMEASSISTANT_STOP

from .api import ApiError
from .cap import Message, visible

FRESH_SECONDS = 900
RETIRE_SECONDS = 7 * 86400
FEED = "weather alert"


@dataclass
class CapHistory:
    """Keep feed and GPS freshness evidence across reloads, in memory only."""

    retired: dict[tuple[str, str, datetime], float] = field(default_factory=dict)
    clock_high: float = 0
    snapshot: tuple[tuple[Message, ...], datetime, float] | None = None
    fixes: dict[str, tuple[tuple, float]] = field(default_factory=dict)


class CapCoordinator:
    def __init__(self, hass, entry, api, gate, history):
        self.hass, self.entry, self.api, self.gate = hass, entry, api, gate
        self.history = history
        self.language = entry.data["language"]
        self.now = lambda: datetime.now(UTC).timestamp()
        self.monotonic = hass.loop.time
        self.jitter = lambda: random.uniform(0, 30)
        self.messages = ()
        self.listeners = set()
        self.last_success = None
        self.last_attempt = None
        self.error = None
        self._deadline = 0
        self._stale = False
        self._timer = None
        self._task = None
        self._stop_listener = None
        self._stopped = False

    def subscribe(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    @property
    def status(self):
        if self.last_success is None:
            return "error" if self.error else "waiting"
        self._stale |= (
            self.monotonic() >= self._deadline
            or self.now() >= self.last_success.timestamp() + FRESH_SECONDS
        )
        if self.error:
            return "error"
        return "stale" if self._stale else "current"

    @property
    def alerts(self):
        # Do not reactivate expired alerts after a backwards wall-clock correction.
        self.history.clock_high = max(self.history.clock_high, self.now())
        return visible(
            self.messages,
            self.history.retired,
            self.language,
            datetime.fromtimestamp(self.history.clock_high, UTC),
        )

    async def start(self):
        # A reconfiguration shares the request gate. Reuse the response only
        # within its original wall-clock and monotonic deadlines.
        if self.history.snapshot is not None:
            messages, received, deadline = self.history.snapshot
            self.history.snapshot = None
            if (
                self.monotonic() < deadline
                and 0 <= self.now() - received.timestamp() < FRESH_SECONDS
            ):
                self.messages, self.last_success, self._deadline = (
                    messages,
                    received,
                    deadline,
                )
                self.last_attempt = received
        self._stop_listener = self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._ha_stopping
        )
        await self.async_refresh()

    async def _ha_stopping(self, _event):
        # HA removes a one-shot listener before dispatching its callback.
        self._stop_listener = None
        await self.stop()

    def _publish(self):
        if self._stopped:
            return
        if self._timer:
            self._timer.cancel()
        self.history.clock_high = max(self.history.clock_high, self.now())
        delays = [30.0]  # Clock changes and request gate checks, no HTTP every tick.
        if self.last_success is not None and self.status == "current":
            delays.extend(
                [
                    self._deadline - self.monotonic(),
                    self.last_success.timestamp() + FRESH_SECONDS - self.now(),
                ]
            )
        for message in self.messages:
            for info in message.localized(self.language):
                delays.extend(
                    value.timestamp() - self.now()
                    for value in (info.effective, info.onset, info.expires)
                    if value is not None and value.timestamp() > self.history.clock_high
                )
        self._timer = self.hass.loop.call_later(max(0.01, min(delays)), self._tick)
        for listener in tuple(self.listeners):
            listener()

    def _tick(self):
        self._publish()
        if (
            not self._stopped
            and self.monotonic() >= self.gate.next_allowed
            and (self._task is None or self._task.done())
        ):
            self.entry.async_create_background_task(
                self.hass, self.async_refresh(), "Vedur CAP refresh"
            )

    async def async_refresh(self):
        if self._stopped:
            return
        if self._task and not self._task.done():
            await asyncio.shield(self._task)
            return
        if self.monotonic() < self.gate.next_allowed:
            self._publish()
            return
        self._task = self.entry.async_create_background_task(
            self.hass, self._fetch(), "Vedur CAP snapshot"
        )
        await asyncio.shield(self._task)

    async def _fetch(self):
        self.last_attempt = datetime.fromtimestamp(self.now(), UTC)
        retry = 0
        try:
            messages = await self.api.snapshot()
            if any(msg.key[2].timestamp() > self.now() + 120 for msg in messages):
                raise ApiError("future_sent_time")
            indexed = {msg.key for msg in messages}
            now = max(self.history.clock_high, self.now())
            retired = {
                key: until
                for key, until in self.history.retired.items()
                if until > now or key in indexed
            }
            for msg in messages:
                if msg.public_actual and msg.kind in {"Update", "Cancel"}:
                    for ref in msg.refs:
                        retired[ref] = now + RETIRE_SECONDS
        except ApiError as err:
            self.error = err.reason
            self.gate.failures += 1
            self.gate.log_result(FEED, err.reason)
            retry = err.retry_after
        else:
            self.messages, self.history.retired = messages, retired
            self.last_success = datetime.fromtimestamp(self.now(), UTC)
            self._deadline = self.monotonic() + FRESH_SECONDS
            self._stale = False
            self.error = None
            self.gate.failures = 0
            self.gate.log_result(FEED)
        finally:
            delay = 300 * min(max(self.gate.failures, 1), 3)
            self.gate.defer(self.monotonic(), max(delay, retry) + self.jitter())
            self._publish()

    async def stop(self):
        self._stopped = True
        if self._timer:
            self._timer.cancel()
        if self._stop_listener:
            self._stop_listener()
            self._stop_listener = None
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self.listeners.clear()
        if self.status == "current":
            self.history.snapshot = (self.messages, self.last_success, self._deadline)
