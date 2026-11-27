"""Refresh completed hours independently of frequent station observations."""

from .coordinator import TemperatureCoordinator
from .rain import PERIOD_SECONDS, PUBLISH_DELAY, RETRY_OFFSET, completed_hour


class RainCoordinator(TemperatureCoordinator):
    def __init__(self, hass, station_id, api, gate, states):
        self.api = api
        self.target = None
        super().__init__(hass, station_id, self._read, gate, states, "precipitation")

    async def _read(self, station_id):
        self.target = completed_hour(self.now())
        return {"precipitation": await self.api.precipitation(station_id, self.target)}

    def _poll_delay(self, retry_after):
        now = self.now()
        target = self.target or completed_hour(now)
        end = target.timestamp()
        # One scheduled request after the hour, plus one later attempt if missing.
        due = end + PERIOD_SECONDS + PUBLISH_DELAY
        accepted = (
            self.state.latest_time == target and self.state.latest_result == "value"
        )
        if not accepted and now < end + RETRY_OFFSET:
            due = end + RETRY_OFFSET
        return max(due - now, super()._poll_delay(retry_after))
