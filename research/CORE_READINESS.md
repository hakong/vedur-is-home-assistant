# Core readiness

Completed November 23, 2026. This covers the bounded backend review from raw
provider response through HA sensors, the forecast action and alert counts.
The branch remains an isolated pilot.

| Product | Trace and evidence | Remaining boundary |
| --- | --- | --- |
| AWS basic measurements | Official 10-minute JSON -> independent field age and quality -> Celsius, percent, m/s, degrees, or hPa. [36-station replay](OBSERVATION_COVERAGE.md) covers omission, same-time changes, out-of-order replies and old data; [eight admitted stations](STATION_ADMISSION.md) have fixed and location HA coverage. | No long-term statistics or extra field admission. Pressure reference levels stay distinct; a good poll does not extend measurement age. |
| Forecast values and condition | Website chart -> exact original valid-time points -> hourly prefix. [Full archive](FORECAST_HORIZON.md) and [cutover capture](WEBSITE_LAUNCH.md) verify raw values, exact icon mapping and no fake observation. | No model issue time, daily output, probability, or inferred current conditions. One always-empty review station remains a forecast pilot case. |
| Forecast rain | Only verified preceding-hour mm from adjacent whole-hour IG points. Missing and gapped intervals are omitted; the verified zero is numeric. [Contract and wet examples](FORECAST_PRECIPITATION.md). | No multi-hour aggregation or permission to relabel as observed intensity. |
| Observed rain | [Final archive](OBSERVED_PRECIPITATION_FINAL.md) shows corrected nulls, counter decreases, old zeros and late values. The collector is gathering delayed-hour evidence. | Deferred; integration must not manufacture rain or no-rain from forecast, a raw counter or a later response. |
| Home, people, trackers | [Location policy](LOCATION_POLICY.md) validates movement, bounded fallback, overrides, shared requests and no per-field station borrowing. | Reviewed stations only; distance is not evidence of local meteorological accuracy. |
| CAP | Official active index plus identity-checked full JSON. [Pilot checks](CAP_PILOT.md) separate empty success from errors and preserve valid timing and language. | Countrywide; no alert delivery guarantees, location filter or persisted supersession after HA restarts. |

## Findings addressed

- Unchanged forecasts could gain a fresh content allowance after a partial
  reply, an unpublishable rain change, or a final-owner reload. The first two
  have synthetic model regressions; the last has an HTTP-to-HA reload regression.
  The full archive replay retains each station's original availability counts
  (45,979 available polls, 7,777 missing, four retained).
- A stale CAP index after reload could revive a captured superseded warning.
  A clock rollback followed by reload could also revive an expired warning.
  The HA process now remembers supersession and clock history without restoring
  alert counts on reload.
- The observation and CAP clients previously followed redirects. All runtime
  feeds now require a response from the requested endpoint and treat a redirect
  as an HTTP failure. Two synthetic loopback tests confirm that alternate JSON
  cannot replace a measurement or turn a failed CAP check into an all-clear.
  A redirect's explicit Retry-After is still respected.
- Expired observations could reappear after a host clock rollback and final-owner
  reload. The regression feeds HA a captured 1474 row, advances time through expiry,
  rolls the clock back and replays the original response. The station now keeps
  per-field freshness bounds in the running HA process, discards the values on
  unload and rejects rejuvenation of the old reading. A newer reading can recover.
  The fixed-station status sensor shows the source field, native unit, original
  observation time and expiry even when the value sensor becomes unavailable.

## Post-launch replay

A consistent snapshot of the new campaign through November 23 08:29:40 UTC has
8,087 completed requests. The actual parsers rechecked all 123 official ten-minute
batch polls across 36 stations and all 1,640 website chart polls across 40 locations.
There were no observation response failures. At all eight admitted stations,
temperature was current except for eight retained polls at 3470; other fields
remain independently checked. This is a short poll sample, not uptime.

Forecast outcomes: 1,400 available, 205 empty and 35 content-expired, all in one
poll round around 06:35 UTC. For 1474, request **3292** at 02:19:50 supplied the
last revision; request **6591** at 06:34:49 succeeded but its 66 remaining future
IG points were unchanged. Request **6780** at 06:49:48 revised all 66 and extended
the horizon by three hourly points. The [complete chart fixture](../tests/fixtures/post-launch-forecast-expiry.json)
replays that expiry and recovery through HA. This was a successful upstream check
without new hourly content; the model issue time and cause are unknown.

Keep the current expiry policy for the pilot. Track recurrence and the impact
of holds over the new campaign before considering a different threshold. Replay
inputs and output reports are local under `data/2026-11-22-core-readiness/`.

## Release implications

Historical issue #4 is addressed for the pilot scope by separating rainfall
amount, period, and measurement/forecast meaning. Issue #5 is covered by exact
provider forecast symbols and no invented observed current icon. Issue #9 is
covered by distinct station/sea-level atmospheric-pressure sensors and native
units. Issue #2 still needs supported-HA-version and distribution checks;
the current suite is pinned to 2026.11.0. Historical branding and asset rights
remain release decisions.

Verification: all 408 tests passed in isolated HA 2026.11.0, covering captured
provider responses and separately labelled controlled faults. Sustained live HA validation,
compatibility, migration and distribution remain [release gates](RELEASE_READINESS.md).
UI work remains deferred.

## SYNOP observed conditions

Use **Observed weather conditions** in setup for Reykjavík (1), Stykkishólmur
(178), or Litla-Ávík (293). This is an optional fixed-station sensor with a
separate diagnostic. It does not affect Home or other location weather, the
automatic station sensors, or forecast icons.

The [official latest SYNOP feed](https://api.vedur.is/weather/observations/synop/latest?station_id=1&station_id=178&station_id=293)
returns both `time` (report time) and `created_time` (when it was entered).
Only `time` determines age. In [the capture](../tests/fixtures/synop-condition.json),
Reykjavík's 06:00 shower report was entered at 06:03 and expires at 06:30,
even if successive replies carry the same report or change its entry time.
The status sensor still shows the original time and raw code after expiry.

Only reviewed [WMO present-weather codes](https://www.nodc.noaa.gov/gtspp/document/codetbls/wmocodes/table4677.html)
for rain, heavy rain, snow, and rain mixed with snow are mapped. Nearby
precipitation, weather from the preceding hour, null codes and ambiguous sky
descriptions do not become a condition. Standard short retention applies if a
report is temporarily missing; a report with an unmapped code withdraws the
prior value. Sparse reports mean this sensor will often be unavailable.
There is no AWS or forecast fallback.

Verification: the complete 434-test suite and Chromium setup passed on HA
2026.11.0. The five focused SYNOP tests also passed on 2026.10.0.
