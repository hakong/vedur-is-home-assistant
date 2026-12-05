# Forecast Horizon: 1, 3, and 6 Hours

**Ship every valid provider point at its own timestamp.** Earlier builds stopped at the hourly prefix; rc6 retains the coarser points without interpolating or inventing rain amounts.

| From the full pre-launch campaign | What it means |
| --- | --- |
| 1,117,959 IG points and 458,044 ECM points | IG usually supplies 67–70 hourly points, followed by 3/6-hour spacing. Sandbúðir's prefix dropped to 46. |
| 3470: 287 populated / 1,057 empty replies; 3229 and four others always empty | Coverage is product-specific. Empty is not permission to borrow another forecast. |
| ECM humidity always null; 252 out-of-range ECM bearings | Omit unusable fields, not valid points. |
| Timeouts, connection reset, TLS hostname mismatch | Retain only within cache deadlines. Never bypass TLS verification. |

**Same-time revision:** 1474's forecast for Nov 15 at 03:00 changed from −6 °C / 2 m/s / 65% to −5 °C / 3 m/s / 62% (requests 240233 → 240428). The last hourly point also moved. A model label alone doesn't identify a run.

## Post-Launch Expiry

- Nov 23: **one shared event** affected 35 stations across 2,320 chart polls. Successful replies hadn't changed enough to renew the then-current cache. All recovered next poll; 1474 requests: 6591 → 6780.
- No equivalent event in 53,760 pre-launch polls. A six-hour limit would have hidden this event, not proved the forecast fresh. The rewrite now tracks content changes for diagnostics rather than expiring a recent, usable reply for being unchanged. See [cache rules](FORECAST_PARSER.md).
- 3471 and 4380 later returned forecasts in 460/461 polls each. [Direct-response fixtures](../tests/fixtures/direct-forecast-admission.json) verify that data belongs to the requested station.

## Pressure, Gust and Condition Follow-Up

- Chart pressure: **hPa**, no assumed sea-level or station-level meaning. No forecast gust field found.
- At staffed Reykjavík, the website repeated a **06:00** shower icon on the **07:00** row. Use the original SYNOP report timestamp for a measured condition, not the website row time.
- A [forecast condition used for the weather display](HA_PRESENTATION.md) remains labeled as forecast-derived.

[Receipt-ordered replay](replay_forecasts.py) · [Mixed-step and rain handling](FORECAST_PRECIPITATION.md).
