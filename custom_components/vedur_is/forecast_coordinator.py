"""Station-local forecasts; expiry and horizon changes do not require a fetch."""

import asyncio
import random
from datetime import UTC, datetime, timedelta

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval

from .api import ApiError
from .forecast import DISPLAY_SOURCE


class ForecastCoordinator:
    feed = "hourly forecast"

    def __init__(self, hass, api, gate, cache):
        self.hass, self.api, self.gate = hass, api, gate
        self.cache = cache
        self.station_id = cache.station_id
        self.now = lambda: datetime.now(UTC)
        self.monotonic = hass.loop.time
        self.jitter = lambda: random.uniform(0, 30)
        self.listeners = set()
        self._last_view = None
        self._task = self._poll = self._clock_check = self._shutdown_listener = None
        self._stopped = False

    @property
    def view(self):
        return self.cache.view(self.now(), self.monotonic())

    @property
    def attributes(self):
        view = self.view
        points = view.points
        return {
            "data_kind": "forecast_only",
            "source": DISPLAY_SOURCE,
            "forecast_station_id": self.station_id,
            "data_status": view.status,
            "last_result": view.last_result,
            "last_successful_check": view.last_success_at,
            "content_changed_at": view.content_changed_at,
            "model_issue_time": None,
            "expiry_reason": view.expiry_reason,
            "forecast_models": sorted({p.model for p in points}),
            "forecast_start": points[0].time if points else None,
            "forecast_end": points[-1].time if points else None,
            "precipitation_period": "preceding hour ending at forecast datetime; omitted if unknown",
        }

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
        # Includes horizon advances and clock jumps; expiry latency is <=30s.
        self._clock_check = async_track_time_interval(
            self.hass, self._tick, timedelta(seconds=30)
        )
        await self.async_refresh()

    async def _ha_stopping(self, _event):
        self._shutdown_listener = None
        await self.stop()

    @callback
    def _tick(self, _now=None):
        if self._stopped:
            return
        view = self.view
        if view != self._last_view:
            self._last_view = view
            for listener in tuple(self.listeners):
                listener()

    def _schedule(self):
        if self._poll:
            self._poll.cancel()
        if not self._stopped:
            self._poll = self.hass.loop.call_later(
                max(0.01, self.gate.next_allowed - self.monotonic()), self._poll_due
            )

    def _poll_due(self):
        if not self._stopped:
            self.hass.async_create_background_task(
                self.async_refresh(), "Vedur forecast poll"
            )

    async def async_refresh(self):
        if self._stopped:
            return
        if self._task and not self._task.done():
            await asyncio.shield(self._task)
            return
        if self.monotonic() < self.gate.next_allowed:
            self._tick()
            self._schedule()
            return
        self._task = self.hass.async_create_background_task(
            self._fetch(), "Vedur forecast request"
        )
        await asyncio.shield(self._task)

    async def _fetch(self):
        request_id = self.cache.next_request_id
        retry = 0
        try:
            payload = await self.api.fetch(self.station_id)
        except ApiError as err:
            self.cache.fail(
                err.reason,
                request_id=request_id,
                now=self.now(),
                monotonic=self.monotonic(),
            )
            retry = err.retry_after
            self.gate.failures += 1
            self.gate.log_result(self._feed_name, err.reason)
        else:
            self.cache.update(
                payload,
                request_id=request_id,
                now=self.now(),
                monotonic=self.monotonic(),
            )
            if self.cache.last_result in {"success", "empty"}:
                self.gate.failures = 0
                self.gate.log_result(self._feed_name)
            else:
                self.gate.failures += 1
                self.gate.log_result(self._feed_name, self.cache.last_result)
        finally:
            delay = (
                900 if not self.gate.failures else min(self.gate.failures * 300, 900)
            )
            self.gate.next_allowed = (
                self.monotonic() + max(delay, retry) + self.jitter()
            )
            self._tick()
            self._schedule()

    async def stop(self):
        if self._stopped:
            return
        self._stopped = True
        if self._poll:
            self._poll.cancel()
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


class DailyForecastCoordinator(ForecastCoordinator):
    """Poll a separate station summary product using the same pacing policy."""

    feed = "daily forecast"

    @property
    def attributes(self):
        from .daily_forecast import SOURCE

        view = self.view
        return {
            "source": SOURCE,
            "forecast_station_id": self.station_id,
            "data_status": view.status,
            "last_result": view.last_result,
            "last_successful_check": view.last_success_at,
        }
