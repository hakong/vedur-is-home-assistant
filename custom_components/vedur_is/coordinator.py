"""One shared observation request with independent measurement ages and quality."""

import asyncio
import logging
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval

from .api import ApiError

_LOGGER = logging.getLogger(__name__)


@dataclass
class RequestGate:
    """Survives entry reloads in this HA process; never stores measurements."""

    next_allowed: float = 0
    failures: int = 0
    unavailable: bool = False

    def log_result(self, feed, error=None, *, no_data=False):
        """Log an outage once, and its recovery once, however often we retry.

        Debug logging shows every failed attempt, including stations without data.
        """
        if error is not None:
            _LOGGER.debug(
                "Fetching %s data failed (attempt %s): %s", feed, self.failures, error
            )
        # A shared cooldown skips requests; only the upstream 429 warns.
        if no_data or error == "host_rate_limited":
            return
        unavailable = error is not None
        if unavailable == self.unavailable:
            return
        self.unavailable = unavailable
        if unavailable:
            _LOGGER.warning("Error fetching %s data: %s", feed, error)
        else:
            _LOGGER.info("Fetching %s data recovered", feed)

    def defer(self, now, delay):
        # An interrupted request didn't fetch the product. Keep a short quiet
        # period for rapid tracker changes without waiting a full polling cycle.
        if asyncio.current_task().cancelling():
            delay = 30
        self.next_allowed = max(self.next_allowed, now + delay)


class TemperatureCoordinator:
    """Read one observation product and track independent field ages."""

    feed = "observation"

    def __init__(
        self, hass, station_id, fetch, gate, states, primary_field="temperature"
    ):
        self.hass = hass
        self.station_id = station_id
        self.fetch = fetch
        self.gate = gate
        self.states = states
        self.state = self.states[primary_field]
        self.last_attempt = None
        self.last_successful_response = None
        self.cadence = None
        self.listeners = set()
        self.now = lambda: datetime.now(UTC).timestamp()
        self.monotonic = hass.loop.time
        self.jitter = lambda: random.uniform(0, 30)
        self._poll = None
        self._expiry = None
        self._last_statuses = None
        self._clock_check = None
        self._shutdown_listener = None
        self._task = None
        self._stopped = False

    @property
    def status(self):
        return self.state.status(self.now(), self.monotonic())

    @property
    def _feed_name(self):
        return f"station {self.station_id} {self.feed}"

    def subscribe(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    async def start(self):
        self._shutdown_listener = self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._ha_stopping
        )
        # A wall-clock jump forward must not wait until the monotonic timer fires.
        self._clock_check = async_track_time_interval(
            self.hass, self._clock_changed, timedelta(seconds=30)
        )
        await self.async_refresh()

    async def _ha_stopping(self, _event):
        # HA removes a one-shot listener before dispatching its callback.
        self._shutdown_listener = None
        await self.stop()

    @callback
    def _clock_changed(self, _now):
        self._publish(clock_check=True)

    def _publish(self, *, clock_check=False):
        if self._stopped:
            return
        if self._expiry:
            self._expiry.cancel()
            self._expiry = None
        now, mono = self.now(), self.monotonic()
        delays = [
            delay
            for state in self.states.values()
            if (delay := state.next_transition(now, mono)) is not None
        ]
        if delays:
            self._expiry = self.hass.loop.call_later(
                max(0.01, min(delays)), self._clock_changed, None
            )
        # Time alone only changes freshness. A fetch can also revise values or timestamps.
        statuses = tuple(state.status(now, mono) for state in self.states.values())
        if clock_check and statuses == self._last_statuses:
            return
        self._last_statuses = statuses
        for listener in tuple(self.listeners):
            listener()

    def _schedule_poll(self):
        if self._poll:
            self._poll.cancel()
        if not self._stopped:
            self._poll = self.hass.loop.call_later(
                max(0.01, self.gate.next_allowed - self.monotonic()), self._poll_due
            )

    def _poll_due(self):
        if not self._stopped:
            self.hass.async_create_background_task(
                self.async_refresh(), "Vedur observation poll"
            )

    async def async_refresh(self):
        if self._stopped:
            return
        if self._task and not self._task.done():
            await asyncio.shield(self._task)
            return
        if self.monotonic() < self.gate.next_allowed:
            self._publish()
            self._schedule_poll()
            return
        self._task = self.hass.async_create_background_task(
            self._fetch(), "Vedur observation request"
        )
        await asyncio.shield(self._task)

    async def _fetch(self):
        self.last_attempt = datetime.fromtimestamp(self.now(), UTC)
        retry = 0
        try:
            readings = await self.fetch(self.station_id)
        except ApiError as err:
            for state in self.states.values():
                state.fail(err.reason)
            self.gate.failures += 1
            self.gate.log_result(
                self._feed_name,
                err.reason,
                # The station has no data, which is not an outage.
                no_data=err.reason == "http_404",
            )
            retry = err.retry_after
        else:
            now, monotonic = self.now(), self.monotonic()
            expiry = None
            if self.cadence is not None:
                self.cadence.observe(readings, now, monotonic)
                expiry = self.cadence.expiry_seconds
            for field, reading in readings.items():
                self.states[field].accept(
                    reading, now, monotonic, expire_seconds=expiry
                )
            self.last_successful_response = datetime.fromtimestamp(self.now(), UTC)
            # Missing fields are data outcomes, not escalating server failures.
            self.gate.failures = 0
            self.gate.log_result(self._feed_name)
        finally:
            self.gate.defer(self.monotonic(), self._poll_delay(retry) + self.jitter())
            self._publish()
            self._schedule_poll()

    def _poll_delay(self, retry_after):
        return max(300 * min(max(self.gate.failures, 1), 3), retry_after)

    async def stop(self):
        if self._stopped:
            return
        self._stopped = True
        for handle in (self._poll, self._expiry):
            if handle:
                handle.cancel()
        if self._clock_check:
            self._clock_check()
        if self._shutdown_listener:
            self._shutdown_listener()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self.listeners.clear()
