"""Explicit present-weather codes from a SYNOP report, never a forecast."""

from dataclasses import replace

from astral import Observer
from astral.sun import elevation

from custom_components.vedur_is.temperature import (
    InvalidResponse,
    Reading,
    observation_time,
    station_row,
)

SYNOP = "official_synop"
# Internal value outside the WMO present-weather code range. The sky is clear
# based on the separate total-cloud field, not an interpreted weather code.
CLOUDLESS = 100
# Geometric center of the solar disk at standard apparent sunrise/sunset.
SUNRISE_ELEVATION_DEGREES = -0.833


def observed_condition(sample):
    if sample.value == CLOUDLESS:
        return "sunny" if dict(sample.source_context)["daylight"] else "clear-night"
    return CONDITIONS[sample.value]


# Reviewed WMO 4677 codes found in the archive. Other codes may describe
# nearby or earlier weather, or describe the sky without a usable condition.
CONDITIONS = {
    50: "rainy",
    51: "rainy",
    53: "rainy",
    58: "rainy",
    60: "rainy",
    61: "rainy",
    62: "rainy",
    63: "rainy",
    64: "rainy",
    65: "pouring",
    68: "snowy-rainy",
    69: "snowy-rainy",
    70: "snowy",
    71: "snowy",
    73: "snowy",
    80: "rainy",
    81: "rainy",
    85: "snowy",
}


def parse_present_weather(payload, station_id):
    row = station_row(payload, station_id)
    if row is None:
        return Reading(None, None, "omitted")
    if type(row.get("type")) is not int or row["type"] != 1:
        raise InvalidResponse("invalid_synop_station")
    stamp = observation_time(row.get("time"))
    if stamp is None:
        return Reading(None, None, "invalid_time")
    code = row.get("w")
    if code is None:
        cover = row.get("n")
        if type(cover) is int and 0 <= cover <= 9:
            context = (("source_field", "n"), ("cloud_cover_oktas", cover))
            if cover == 0:
                return Reading(stamp, CLOUDLESS, "value", source_context=context)
            # An explicit report of cloud or an obscured sky withdraws an old
            # clear condition. Do not guess a general sky condition from it.
            return Reading(
                stamp,
                None,
                "quality_rejected",
                cover,
                ("clear_sky_not_observed",),
                context,
            )
        return Reading(stamp, None, "null" if "w" in row else "missing_field")
    if type(code) is not int or not 0 <= code <= 99:
        return Reading(
            stamp, None, "quality_rejected", quality_flags=("invalid_weather_code",)
        )
    text = row.get("w_txt_en")
    context = (("weather_code", code),)
    if isinstance(text, str) and len(text) <= 250:
        context += (("weather_description", text),)
    if code not in CONDITIONS:
        # A newer report describing past/nearby or ambiguous weather must
        # not keep an old mapped condition active.
        return Reading(
            stamp,
            None,
            "quality_rejected",
            code,
            ("unmapped_weather_code",),
            context,
        )
    return Reading(stamp, code, "value", source_context=context)


def clear_sky_in_daylight(reading, position):
    """Resolve verified clear skies using the observation time and station."""
    observer = Observer(position.latitude, position.longitude)
    angle = elevation(observer, reading.time, with_refraction=False)
    return replace(
        reading,
        source_context=(
            *reading.source_context,
            ("daylight", angle >= SUNRISE_ELEVATION_DEGREES),
        ),
    )
