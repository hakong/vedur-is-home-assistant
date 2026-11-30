# Core readiness

Completed November 23, 2026. This covers the bounded backend review from raw
provider response through HA sensors, the forecast action and alert counts.
The branch remains an isolated pilot.

| Product | Trace and evidence | Remaining boundary |
| --- | --- | --- |
| AWS basic measurements | Official 10-minute JSON -> independent field age and quality -> Celsius, percent, m/s, degrees, or hPa. [36-station replay](OBSERVATION_COVERAGE.md) covers omission, same-time changes, out-of-order replies and old data; [eight admitted stations](STATION_ADMISSION.md) have fixed and location HA coverage. | No long-term statistics or extra field admission. Pressure reference levels stay distinct; a good poll does not extend measurement age. |
| Forecast values and condition | Website chart -> exact original valid-time points -> hourly prefix. [Full archive](FORECAST_HORIZON.md) and [cutover capture](WEBSITE_LAUNCH.md) verify raw values, exact icon mapping and no fake observation. | No model issue time, daily output, probability, or inferred current conditions. One always-empty review station remains a forecast pilot case. |
| Forecast rain | Only verified preceding-hour mm from adjacent whole-hour IG points. Missing and gapped intervals are omitted; the verified zero is numeric. [Contract and wet examples](FORECAST_PRECIPITATION.md). | No multi-hour aggregation or permission to relabel as observed intensity. |
| Observed rain | [Completed hourly amounts](RAIN_COMPARISON.md#november-27-station-admission) from single, complete batches of six ten-minute readings. | Four fixed stations; no intensity or substitution from other products. Missing detail still leaves gaps. |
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

## Legacy issue review

November 30, 2026. Reviewed the old integration's open and closed issues against
the current rewrite, including follow-up comments. This does not change the
status of the legacy release or its issues.

| Issue | Rewrite verdict |
| --- | --- |
| [#2: Registry deprecation and wrong issue URL](https://github.com/hakong/vedur-is-home-assistant/issues/2) | Fixed. No iteration or mapping access to `device_registry.devices`; entities declare `DeviceInfo` and HA manages the registry. The manifest points to `hakong`, not `hakongi`. |
| [#4: Rain amount versus intensity and availability](https://github.com/hakong/vedur-is-home-assistant/issues/4) | Ambiguous units and premature expiry addressed for admitted stations, now including the reporter's station 1470. `Hourly precipitation` is mm for a completed hour with explicit start and end; a failed check does not reset the measurement age or immediately evict a still-valid amount, and an independent deadline expires it after 90 minutes. No intensity entity or guarantee of continuous data. |
| [#5: Sunny at night](https://github.com/hakong/vedur-is-home-assistant/issues/5) | Fixed for forecasts: `ClearSkyNight` is `clear-night` with no hardcoded hours or XML fallback. The old current-condition automation is not a drop-in equivalent: a forecast icon is never presented as an observation, and 1470 has no observed-condition entity. |
| [#9: Atmospheric pressure device class](https://github.com/hakong/vedur-is-home-assistant/issues/9) | Fixed. Station and sea-level pressure are separate `atmospheric_pressure` sensors in native hPa, tested through HA with pressure-unit conversion. |
| [#10: Website API domain move](https://github.com/hakong/vedur-is-home-assistant/issues/10) | Fixed. Website chart and rain requests and device links use `www.vedur.is`; official observations and CAP remain on `api.vedur.is`. Older names in fixtures and source identifiers do not select a network host. |

**Reykjavik rain follow-up:** Post-launch archive through November 30, 21:15
UTC. All 1,681 direct detail requests for `stationId=1470` returned HTTP 200
with a JSON 404. The website route `stationId=1` returned 883 arrays whose
4,649 rows all explicitly say `station: 1470`. There were 549 complete replies
covering 178 distinct hours. The website table had values for 177 of those
hours, all matching the six-reading sums, including 65 wet hours. Example:
requests `14961` (detail) and `14998` (table), 0.3 mm for the hour ending
November 23 at 16:00 UTC. Request `185007` returned the direct JSON 404;
`185005` returned six `1470` rows via route `1` for the same hour.

The 1470 rain entry now requests website route `1` and still requires every
returned row to identify station `1470`. The config entry, entities, validation
and measurement timestamps remain tied to 1470. There is no substitution of
SYNOP station 1 in other products or acceptance of a partial detail batch.

Across 36 archived website detail lookup IDs, 25 returned their own station ID,
four returned a different AWS ID, and seven had no usable list. The confirmed
website-to-AWS pairs are `1 -> 1470` (Reykjavik), `178 -> 2050`
(Stykkisholmur), `293 -> 2691` (Litla-Avik), and `931 -> 6515` (Hjardarland).
Example detail request IDs: `10661`, `10664`, `10667`, and `10688`, respectively.
The active official catalogue (request `163184`) has a shared WIGOS identifier
for each pair. It provides 17 active automatic/non-automatic paired candidates,
not a documented table of website routing overrides. Verify the route's actual
row ID and interval totals per station before using an override for measured rain.

Re-review verification: 458 tests passed offline on HA 2026.11.0, and six
focused tests passed on 2026.10.0, covering station setup/removal, atmospheric
pressure units, rain retention/expiry, and forecast conditions and separation.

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
precipitation, weather from the preceding hour and ambiguous codes do not
become a condition. When the report has no `w`, only exact `n: 0` (zero
[total cloud cover](https://www.nodc.noaa.gov/archive/arc0021/0000907/1.1/data/0-data/HTML/WMO-CODE/WMO2700.HTM))
permits a clear condition. Compute day/night at the staffed station and
original report time using solar elevation and the [standard sunrise/sunset
threshold](https://gml.noaa.gov/grad/solcalc/calcdetails.html). An obscured sky
does not count as clear. An explicit but unhandled `w` does not become clear
just because `n` is zero. The standard 30-minute expiry applies to either
kind of observed condition; there is no AWS or forecast fallback.

Coordinates for clear-sky solar calculations and nearest-station selection now
come from the official active station catalogue. The two features share an
in-memory cache for 24 hours, with failed requests briefly cached to avoid
repeating them across entries. Location entries read the catalogue at setup or
reload; observed clear reports read it on demand. A missing or invalid coordinate
cannot be used for either calculation. The catalogue supplies station metadata,
not proof that a station has a usable rain or forecast feed; product admission
still depends on verified responses.

Four two-week samples (January, April, July and October 2026) covering all
eight active staffed stations returned 2,968 reports. All eight supplied a
usable cloud-cover reading at least once. Exactly 51 reports had
`n: 0`: Stykkisholmur 37, Reykjavik 10, Dalatangi 2, Litla-Avik 1, and
Grimsstadir 1. All had null `w`. This supports all three admitted SYNOP
stations but not continuous conditions: most reports are several hours
apart, and automatic station 1470 does not inherit observations from SYNOP
station 1. Other staffed stations were not added. A dashboard forecast
condition would need an explicit forecast label and valid time, rather than
filling this sensor with forecast data.

[Captured tests](../tests/fixtures/synop-condition.json) include clear daytime
on January 3 at 12:00 and clear night on November 9 at 06:00 at Stykkisholmur.
The parser/solar replay classified all 48 clear reports at the three admitted
stations (45 night, three daylight). All 461 tests passed on HA 2026.11.0;
eight focused tests passed on 2026.10.0. Full coverage replies remain under
ignored `data/`.
