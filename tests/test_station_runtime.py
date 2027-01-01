"""Shared lifecycle tests with real HA timers and explicitly synthetic API inputs."""

import asyncio
import tempfile
import unittest
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

from tests.test_forecast import HA_AVAILABLE

if HA_AVAILABLE:
    from homeassistant.core import HomeAssistant

    from custom_components.vedur_is.api import ApiError
    from custom_components.vedur_is.location import FORECASTS, OBSERVATIONS
    from custom_components.vedur_is.rain import RAIN
    from custom_components.vedur_is.station_runtime import StationRuntime
    from custom_components.vedur_is.temperature import parse_observations


@unittest.skipUnless(HA_AVAILABLE, "Run in the pinned HA container")
class SharedStationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.hass = HomeAssistant(self.temp.name)
        self.obs, self.forecast = AsyncMock(), AsyncMock()
        self.obs.observations.side_effect = lambda sid: parse_observations(
            [{"station": sid, "time": datetime.now(UTC).isoformat(), "t": 8}], sid
        )
        self.forecast.fetch.return_value = {"today": [], "nextDays": []}
        self.pool = StationRuntime(self.hass, self.obs, self.forecast, AsyncMock())

    async def asyncTearDown(self):
        await self.pool.stop()
        await self.hass.async_stop(force=True)
        self.temp.cleanup()

    async def test_restart_restores_only_the_schedule_and_only_for_matching_station(
        self,
    ):
        now = int(datetime.now(UTC).timestamp())
        stamp = now - 45 * 60
        saved = {"interval": 3600, "confirmed": stamp - 3600}
        await self.pool._store.async_save({"1474": saved})
        self.obs.observations.side_effect = lambda sid: parse_observations(
            [
                {
                    "station": sid,
                    "time": datetime.fromtimestamp(stamp, UTC).isoformat(),
                    "t": 8,
                }
            ],
            sid,
        )
        first = await self.pool.acquire(OBSERVATIONS, 1474)
        other = await self.pool.acquire(OBSERVATIONS, 31475)
        self.assertEqual(first.coordinator.status, "retained")
        self.assertEqual(other.coordinator.status, "stale")
        self.assertEqual(self.obs.observations.await_count, 2)

    async def test_concurrent_consumers_share_one_initial_request(self):
        leases = await asyncio.gather(
            *(self.pool.acquire(OBSERVATIONS, 1474) for _ in range(4))
        )
        self.assertEqual(self.obs.observations.await_count, 1)
        coordinator = leases[0].coordinator
        self.assertTrue(all(lease.coordinator is coordinator for lease in leases))
        await leases[0].release()
        await leases[0].release()
        self.assertFalse(coordinator._stopped)
        for lease in leases[1:]:
            await lease.release()
        self.assertTrue(coordinator._stopped)
        self.assertFalse(self.pool._slots)

    async def test_distinct_stations_and_products_never_share_data_or_gates(self):
        leases = [
            await self.pool.acquire(OBSERVATIONS, 1474),
            await self.pool.acquire(FORECASTS, 1474),
            await self.pool.acquire(OBSERVATIONS, 31475),
        ]
        self.assertEqual(len({id(x.coordinator) for x in leases}), 3)
        self.assertEqual(len({id(x.coordinator.gate) for x in leases}), 3)
        self.assertEqual(self.obs.observations.await_count, 2)
        self.assertEqual(self.forecast.fetch.await_count, 1)
        self.assertEqual(leases[1].coordinator.view.status, "missing")

    async def test_cancel_one_waiter_does_not_cancel_shared_start(self):
        entered, finish = asyncio.Event(), asyncio.Event()

        async def fetch(_sid):
            entered.set()
            await finish.wait()
            return {"today": [], "nextDays": []}

        self.forecast.fetch.side_effect = fetch
        first = asyncio.create_task(self.pool.acquire(FORECASTS, 1474))
        await entered.wait()
        second = asyncio.create_task(self.pool.acquire(FORECASTS, 1474))
        await asyncio.sleep(0)
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        finish.set()
        lease = await second
        self.assertFalse(lease.coordinator._stopped)
        self.assertEqual(self.forecast.fetch.await_count, 1)
        await lease.release()

    async def test_cancel_only_waiter_stops_request_and_keeps_quiet_gate(self):
        for product, request in (
            (FORECASTS, self.forecast.fetch),
            (OBSERVATIONS, self.obs.observations),
            (RAIN, self.pool.rain_api.precipitation),
        ):
            with self.subTest(product=product):
                await self._cancel_unshared_request(product, request)

    async def _cancel_unshared_request(self, product, request):
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def fetch(*args):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        request.side_effect = fetch
        task = asyncio.create_task(self.pool.acquire(product, 1474))
        await entered.wait()
        before = self.hass.loop.time()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(cancelled.is_set())
        self.assertFalse(self.pool._slots)
        request.side_effect = AssertionError("Unexpected immediate retry")
        lease = await self.pool.acquire(product, 1474)
        self.assertEqual(request.await_count, 1)
        due = lease.coordinator.gate.next_allowed
        self.assertGreaterEqual(due, before + 30)
        self.assertLessEqual(due, self.hass.loop.time() + 30)
        await lease.release()

    async def test_final_release_preserves_sample_and_request_gate(self):
        lease = await self.pool.acquire(OBSERVATIONS, 1474)
        old = lease.coordinator
        self.assertEqual(old.state.sample.value, 8)
        await lease.release()
        replacement = await self.pool.acquire(OBSERVATIONS, 1474)
        self.assertIsNot(replacement.coordinator, old)
        self.assertIs(replacement.coordinator.gate, old.gate)
        self.assertIs(replacement.coordinator.state.sample, old.state.sample)
        self.assertEqual(self.obs.observations.await_count, 1)

    async def test_joining_does_not_renew_measurement_age_or_fetch(self):
        first = await self.pool.acquire(OBSERVATIONS, 1474)
        c = first.coordinator
        sample = c.state.sample
        c.now = lambda: sample.expires_at + 1
        second = await self.pool.acquire(OBSERVATIONS, 1474)
        self.assertEqual(second.coordinator.status, "stale")
        self.assertIs(second.coordinator.state.sample, sample)
        self.assertEqual(self.obs.observations.await_count, 1)

    async def test_start_exception_releases_all_owners_and_allows_retry(self):
        with patch(
            "custom_components.vedur_is.station_runtime.ForecastCoordinator.start",
            new=AsyncMock(side_effect=RuntimeError("synthetic setup fault")),
        ):
            results = await asyncio.gather(
                self.pool.acquire(FORECASTS, 1474),
                self.pool.acquire(FORECASTS, 1474),
                return_exceptions=True,
            )
        self.assertTrue(all(isinstance(r, RuntimeError) for r in results))
        self.assertFalse(self.pool._slots)
        lease = await self.pool.acquire(FORECASTS, 1474)
        self.assertEqual(lease.coordinator.view.status, "missing")

    async def test_retry_after_is_not_bypassed_by_new_consumer(self):
        self.forecast.fetch.side_effect = ApiError("http_429", 7200)
        first = await self.pool.acquire(FORECASTS, 1474)
        gate = first.coordinator.gate
        second = await self.pool.acquire(FORECASTS, 1474)
        self.assertIs(second.coordinator.gate, gate)
        self.assertGreaterEqual(gate.next_allowed - self.hass.loop.time(), 7199)
        await second.coordinator.async_refresh()
        self.assertEqual(self.forecast.fetch.await_count, 1)

    async def test_acquire_waits_for_previous_teardown(self):
        first = await self.pool.acquire(FORECASTS, 1474)
        entered, finish = asyncio.Event(), asyncio.Event()
        original = first.coordinator.stop

        async def stop():
            entered.set()
            await finish.wait()
            await original()

        with patch.object(first.coordinator, "stop", stop):
            releasing = asyncio.create_task(first.release())
            await entered.wait()
            acquiring = asyncio.create_task(self.pool.acquire(FORECASTS, 1474))
            await asyncio.sleep(0)
            self.assertFalse(acquiring.done())
            finish.set()
            await releasing
            second = await acquiring
        self.assertIsNot(first.coordinator, second.coordinator)
        self.assertEqual(self.forecast.fetch.await_count, 1)

    async def test_cancel_release_cannot_orphan_the_coordinator(self):
        lease = await self.pool.acquire(FORECASTS, 1474)
        entered, finish = asyncio.Event(), asyncio.Event()
        original = lease.coordinator.stop

        async def stop():
            entered.set()
            await finish.wait()
            await original()

        with patch.object(lease.coordinator, "stop", stop):
            task = asyncio.create_task(lease.release())
            await entered.wait()
            closing = self.pool._slots[(FORECASTS, 1474)].closing
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            finish.set()
            await closing
        self.assertTrue(lease.coordinator._stopped)
        self.assertFalse(self.pool._slots)

    async def test_shutdown_cancels_active_start_and_blocks_new_work(self):
        entered = asyncio.Event()

        async def fetch(_sid):
            entered.set()
            await asyncio.Event().wait()

        self.forecast.fetch.side_effect = fetch
        task = asyncio.create_task(self.pool.acquire(FORECASTS, 1474))
        await entered.wait()
        await self.pool.stop()
        await asyncio.gather(task, return_exceptions=True)
        self.assertFalse(self.pool._slots)
        with self.assertRaises(RuntimeError):
            await self.pool.acquire(FORECASTS, 1474)

    async def test_unrecognized_product_and_malformed_ids_rejected_before_fetch(self):
        for product, sid in (
            (OBSERVATIONS, 0),
            (FORECASTS, -1),
            ("xml", 1474),
            (OBSERVATIONS, "1474"),
            (FORECASTS, True),
        ):
            with self.assertRaises(ValueError):
                await self.pool.acquire(product, sid)
        self.assertFalse(self.pool._slots)
        self.obs.observations.assert_not_called()
        self.forecast.fetch.assert_not_called()
