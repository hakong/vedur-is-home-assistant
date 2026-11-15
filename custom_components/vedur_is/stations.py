"""Deliberately bounded pilot admission, not an inferred national capability list."""

# Ten-minute source cadence reviewed in research/BASIC_OBSERVATIONS.md.
PILOT_STATIONS = {
    1474: "Garðabær Urriðaholt (1474) - Veðurstofa Íslands",
    31475: "Garðabær - Kauptún (31475) - Vegagerðin",
    3470: "Akureyri lögreglustöð (3470) - Veðurstofa Íslands",
    3229: "Blönduvirkjun (3229) - Landsvirkjun",
}

# Forecast evidence includes Reykjavik; admission does not imply observation support.
FORECAST_STATIONS = {1470: "Reykjavík (1470)", **PILOT_STATIONS}
