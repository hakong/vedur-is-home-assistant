"""Measured precipitation amounts for one completed hour, never rates."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from .temperature import InvalidResponse, Reading, numeric, observation_time

RAIN = "website_hourly_precipitation"
PERIOD_SECONDS = 3600
PUBLISH_DELAY = 20 * 60
RETRY_OFFSET = 35 * 60
PARTIAL_RETRY_OFFSET = 50 * 60
CURRENT_SECONDS = PERIOD_SECONDS + PUBLISH_DELAY
EXPIRE_SECONDS = 90 * 60


def completed_hour(now):
    """Select the latest hour that has had time to arrive, including at startup."""
    end = ((now - PUBLISH_DELAY) // PERIOD_SECONDS) * PERIOD_SECONDS
    return datetime.fromtimestamp(end, UTC)


def parse_precipitation(payload, end):
    """Sum the six exact, nonoverlapping ten-minute amounts from one response."""
    if end.tzinfo is None or end.timestamp() % PERIOD_SECONDS:
        raise InvalidResponse("invalid_hour_end")
    end = end.astimezone(UTC)
    if not isinstance(payload, list) or len(payload) > 6:
        raise InvalidResponse("invalid_hour_response")
    expected = {end - timedelta(minutes=i * 10) for i in range(6)}
    rows = {}
    source_id = None
    for row in payload:
        station = row.get("station") if isinstance(row, dict) else None
        if type(station) is not int or station <= 0:
            raise InvalidResponse("invalid_station")
        if source_id is not None and station != source_id:
            raise InvalidResponse("mixed_stations")
        source_id = station
        stamp = observation_time(row.get("observationTime"))
        if stamp not in expected or stamp in rows:
            raise InvalidResponse("invalid_interval")
        rows[stamp] = row
    amounts = {
        stamp: row["precipitation"]
        for stamp, row in rows.items()
        if row.get("precipitation") is not None
    }
    if any(not numeric(value) or value < 0 for value in amounts.values()):
        raise InvalidResponse("invalid_precipitation")
    if missing := sorted(expected - amounts.keys()):
        result = (
            "null"
            if any("precipitation" in rows.get(stamp, {}) for stamp in missing)
            else "missing_field"
        )
        return Reading(
            end,
            None,
            result,
            source_context=(
                ("received_amounts", len(amounts)),
                (
                    "missing_interval_ends",
                    tuple(stamp.isoformat() for stamp in missing),
                ),
            ),
        )
    amount = float(sum(Decimal(str(value)) for value in amounts.values()))
    if not numeric(amount):
        raise InvalidResponse("invalid_precipitation")
    # The website can fill an unmeasured hour with six zero amounts.
    if amount == 0 and not any(
        numeric(counter := row.get("accumulatedPrecipitation")) and counter >= 0
        for row in rows.values()
    ):
        return Reading(
            end,
            None,
            "null",
            source_context=(
                ("measurement_station_id", source_id),
                ("reason", "zero_without_gauge_counter"),
            ),
        )
    return Reading(
        end, amount, "value", source_context=(("measurement_station_id", source_id),)
    )
