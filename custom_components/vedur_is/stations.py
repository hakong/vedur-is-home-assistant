"""Deliberately bounded pilot admission, not an inferred national capability list."""

# Admission evidence: research/BASIC_OBSERVATIONS.md and STATION_ADMISSION.md.
PILOT_STATIONS = {
    1474: "Garðabær Urriðaholt (1474) - Veðurstofa Íslands",
    31475: "Garðabær - Kauptún (31475) - Vegagerðin",
    3470: "Akureyri lögreglustöð (3470) - Veðurstofa Íslands",
    3229: "Blönduvirkjun (3229) - Landsvirkjun",
    1470: "Reykjavík (1470) - Veðurstofa Íslands",
    3471: "Akureyri - Krossanesbraut (3471) - Veðurstofa Íslands",
    4380: "Bakkagerði (4380) - Veðurstofa Íslands - Ofanflóð",
    5960: "Hallormsstaðaháls (5960) - Landsnet",
}

# Blonduvirkjun (3229) has observations, but its forecast replies were always empty.
FORECAST_STATIONS = {
    1470: "Reykjavík (1470)",
    **{sid: PILOT_STATIONS[sid] for sid in (1474, 31475, 3470)},
}
# The fixed picker can admit verified charts without changing automatic selection.
FIXED_FORECAST_STATIONS = {
    **FORECAST_STATIONS,
    **{sid: PILOT_STATIONS[sid] for sid in (3471, 4380)},
}

# Separate reports at these IDs; never treated as aliases for AWS instruments.
SYNOP_STATIONS = {
    1: "Reykjavík (1)",
    178: "Stykkishólmur (178)",
    293: "Litla-Ávík (293)",
}

# Verified wet and dry whole hours against the website observation table.
RAIN_STATIONS = {
    1470: "Reykjavík",
    1474: "Garðabær Urriðaholt",
    3471: "Akureyri - Krossanesbraut",
    4380: "Bakkagerði",
}

# Website lookup only; the rain parser still requires the configured station ID.
RAIN_LOOKUP_IDS = {1470: 1}
