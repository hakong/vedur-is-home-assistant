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

# Reviewed public coordinates from research/stations.json; not a national catalogue.
STATION_LOCATIONS = {
    1470: (64.1288375854, -21.9082202911),
    1474: (64.0711669922, -21.9106693268),
    31475: (64.0796508789, -21.9028701782),
    3470: (65.6855773926, -18.1002292633),
    3229: (65.4164962769, -19.821100235),
}
