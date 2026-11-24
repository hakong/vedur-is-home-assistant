"""Explicit present-weather codes from a SYNOP report, never a forecast."""

from .temperature import InvalidResponse, Reading, observation_time, station_row

SYNOP = "official_synop"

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
