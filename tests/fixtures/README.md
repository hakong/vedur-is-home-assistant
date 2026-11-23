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

`observation-coverage.json` adds original-row excerpts from the completed
November 1-15 campaign. The full-campaign official ten-minute replay selected
17 field/reason examples, including paired wind withdrawals and a numeric bearing
revision discovered beyond the earlier snapshot cutoff. Values, source timestamps,
receipt times, request URLs/IDs and full-body hashes are preserved. Rows contain
only the eight studied fields and bearing text; hashes identify the full archived
response, not this reserialized excerpt. Model tests keep original station IDs;
the two HTTP-to-HA regressions explicitly remap the ID to their fixed 1474 harness.

`station-admission.json` retains ten full public official-API responses from the
November 17 bounded parity probe, including raw body strings and SHA-256 hashes.
It also contains four original station excerpts from archived request 1, with
unaltered values/times/IDs. New fixed-station HTTP-to-HA tests use the individual
basic responses; location tests use the archived rows with controlled clocks and
explicitly synthetic movement/failures/recovery. Probe numbers are not promises
of ongoing availability or forecasts.

`forecast-horizon.json` contains complete decoded chart bodies for requests
240233/240428 (1474, final-day revision) and 75087 (6975, shortened future hourly
horizon). Original times, values and request identities are unchanged. Archive
hashes identify the saved wire bodies; `decoded_sha256` verifies each fixture's
UTF-8 `raw_body` after HTTP content decoding. Parser tests use all three without
station remapping. HTTP-to-HA tests replay the 1474 pair with receiving clocks;
separate labelled tests deliberately mutate missing rain or only the ECM tail.

`observed-precipitation-final.json` contains selected unchanged public response
rows from the completed campaign: receipt-time wet/incomplete windows, same-time
rain revisions, a backwards latest timestamp, old numeric rain and raw counter
decreases. Each source includes request ID/URL, receipt time and full archived wire
body hash (not an excerpt hash). Derived ages/sums are explicitly separate from
provider rows. `test_observed_precipitation_final.py` tests these captured cases;
its synthetic audit events separately exercise late arrivals, omissions and null
corrections. Neither fixture nor tests imply observed-rain support in HA.

`post-launch-forecast.json` preserves the complete Urriðaholt chart body fetched
directly from `www.vedur.is` on November 22. The original response SHA-256, URL
and receipt time are retained. The HA test serves the original body from a
loopback copy of that route and verifies condition, forecast values and unknown
first precipitation interval without changing the provider timestamps.

`post-launch-forecast-expiry.json` contains three complete Urriðaholt chart
responses from the separate November 22 collector campaign. At the November
23 expiry check the 66 remaining future IG point objects were unchanged; all
66 were revised by the recovery poll. The loopback HA test preserves receipt
times, valid times and numbers. Full archived body hashes and a separate decoded
hash are kept. This is a captured expiry/recovery, not proof of model-run age.
