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

# Use the staffed observation coordinates, not those of the automatic gauge.
SYNOP_LOCATIONS = {
    1: (64.1288833618, -21.9081897736),
    178: (65.0740280151, -22.7338790894),
    293: (66.0211715698, -21.4248409271),
}

# Verified wet and dry whole hours against the website observation table.
RAIN_STATIONS = {
    1474: "Garðabær Urriðaholt",
    3471: "Akureyri - Krossanesbraut",
    4380: "Bakkagerði",
}

# Reviewed public coordinates from research/stations.json; not a national catalogue.
STATION_LOCATIONS = {
    1470: (64.1288375854, -21.9082202911),
    1474: (64.0711669922, -21.9106693268),
    31475: (64.0796508789, -21.9028701782),
    3470: (65.6855773926, -18.1002292633),
    3229: (65.4164962769, -19.821100235),
    3471: (65.6961212158, -18.1113204956),
    4380: (65.5235214233, -13.8167295456),
    5960: (65.0795288086, -14.6747503281),
}
