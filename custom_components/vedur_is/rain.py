"""Measured precipitation amounts for one completed hour, never rates."""

from datetime import UTC, datetime

from .temperature import InvalidResponse, Reading, numeric, observation_time

RAIN = "website_hourly_precipitation"  # Stable key for existing entries and entities.
RAIN_SOURCE = "official_aws_hourly"
COMPLETE_MEASUREMENTS = 6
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


def parse_precipitation(payload, station_id, end):
    """Read the provider's complete total for this station and hour."""
    if end.tzinfo is None or end.timestamp() % PERIOD_SECONDS:
        raise InvalidResponse("invalid_hour_end")
    end = end.astimezone(UTC)
    if not isinstance(payload, list):
        raise InvalidResponse("invalid_hour_response")
    matching = None
    for row in payload:
        station = row.get("station") if isinstance(row, dict) else None
        if type(station) is not int or station != station_id:
            raise InvalidResponse("wrong_station")
        if observation_time(row.get("time")) != end:
            continue
        if matching is not None:
            raise InvalidResponse("duplicate_hour")
        matching = row
    if matching is None:
        return Reading(end, None, "omitted")

    count = matching.get("count_measurements")
    coverage = (("count_measurements", count if type(count) is int else None),)
    if type(count) is not int or count != COMPLETE_MEASUREMENTS:
        return Reading(end, None, "missing_field", source_context=coverage)
    if "r" not in matching:
        return Reading(end, None, "missing_field", source_context=coverage)
    if (amount := matching["r"]) is None:
        return Reading(end, None, "null", source_context=coverage)
    if not numeric(amount) or amount < 0:
        raise InvalidResponse("invalid_precipitation")
    return Reading(
        end,
        amount,
        "value",
        source_context=(("measurement_station_id", station_id), *coverage),
    )
