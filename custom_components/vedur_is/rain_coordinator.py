"""Refresh completed hours independently of frequent station observations."""

import logging
from datetime import UTC, datetime, timedelta

from .api import ApiError
from .coordinator import TemperatureCoordinator
from .rain import (
    COMPLETE_MEASUREMENTS,
    PARTIAL_RETRY_OFFSET,
    PERIOD_SECONDS,
    PUBLISH_DELAY,
    RAIN_SOURCE,
    RETRY_OFFSET,
    completed_hour,
)

_LOGGER = logging.getLogger(__name__)


class RainCoordinator(TemperatureCoordinator):
    feed = "hourly precipitation"

    def __init__(self, hass, station_id, api, gate, states):
        self.api = api
        self.target = None
        self.partial_coverage = None
        super().__init__(hass, station_id, self._read, gate, states, "precipitation")

    async def _read(self, station_id):
        self.target = completed_hour(self.now())
        self.partial_coverage = None
        try:
            reading = await self.api.precipitation(station_id, self.target)
        except ApiError as err:
            _LOGGER.debug(
                "Hourly precipitation for station %s ending %s: %s",
                station_id,
                self.target.isoformat(),
                err.reason,
            )
            raise
        _LOGGER.debug(
            "Hourly precipitation for station %s ending %s: %s (instrument %s)",
            station_id,
            self.target.isoformat(),
            reading.result,
            dict(reading.source_context).get("measurement_station_id"),
        )
        if reading.result in {"missing_field", "null"}:
            self.partial_coverage = dict(reading.source_context)
        return {"precipitation": reading}

    @property
    def attributes(self):
        sample = self.state.sample
        return {
            "source_product": RAIN_SOURCE,
            "source_field": "r",
            "station_id": self.station_id,
            "data_status": self.status,
            "latest_result": self.state.latest_result,
            "requested_period_end": self.target.isoformat() if self.target else None,
            "partial_coverage": self.partial_coverage,
            "last_attempt": self.last_attempt,
            "last_successful_response": self.last_successful_response,
            **(
                {
                    **dict(sample.source_context),
                    "period_start": (
                        sample.time - timedelta(seconds=PERIOD_SECONDS)
                    ).isoformat(),
                    "period_end": sample.time.isoformat(),
                    "expires_at": datetime.fromtimestamp(
                        sample.expires_at, UTC
                    ).isoformat(),
                }
                if sample
                else {}
            ),
        }

    def _poll_delay(self, retry_after):
        now = self.now()
        target = self.target or completed_hour(now)
        end = target.timestamp()
        # Allow a last attempt for published partial hours, not empty or failed replies.
        due = end + PERIOD_SECONDS + PUBLISH_DELAY
        accepted = (
            self.state.latest_time == target and self.state.latest_result == "value"
        )
        if not accepted and now < end + RETRY_OFFSET:
            due = end + RETRY_OFFSET
        elif (
            self.partial_coverage
            and (count := self.partial_coverage.get("count_measurements")) is not None
            and 0 < count < COMPLETE_MEASUREMENTS
            and now < end + PARTIAL_RETRY_OFFSET
        ):
            due = end + PARTIAL_RETRY_OFFSET
        return max(due - now, super()._poll_delay(retry_after))
