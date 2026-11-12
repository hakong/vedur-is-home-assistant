Provider excerpts captured November 1, 2026, approximately 22:50-22:53 UTC.
JSON lists were shortened to one station / two forecast or detail records;
XML was reduced to one station and two forecast points. Values were not changed.
The full byte-for-byte responses remain in the private research archive.

Sources: XML `type=obs` and `type=forec`, and Gottvedur `observations/latest`,
`observations/detailsByHour`, `observations/observationStations`,
`forecasts/highChart`, and `forecasts/forecastStations`.
These fixtures describe response shapes, not guaranteed measurement semantics.
Weather data originates from the Icelandic Met Office; this project is unofficial.

`review_cases.json` adds 19 excerpts for the November 12 evidence re-review.
Each includes the original request ID, URL, request/receipt times and body SHA-256.
JSON objects/fields and XML station elements were selected and reserialized;
measurement values were not changed. The hash identifies the full archived wire
body, not the excerpt. These cases cover actual partial/revised records, product
period differences, error envelopes and coded values. Synthetic faults are
created explicitly in `test_audit.py`, not presented as provider captures.
