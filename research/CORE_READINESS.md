# Core Readiness

| Product | Evidence | Limit |
| --- | --- | --- |
| AWS measurements | [36-station replay](OBSERVATION_COVERAGE.md) and [HTTP-to-HA tests](../tests/test_temperature_runtime.py) | Field age is not fetch age. Missing fields stay missing. |
| Chart forecasts | [Full archive](FORECAST_HORIZON.md), [cutover](WEBSITE_LAUNCH.md), and [rain windows](FORECAST_PRECIPITATION.md) | No issue time, probability, forecast gusts, or daily summaries. |
| Measured rain | [Complete detail windows match the website](RAIN_COMPARISON.md) | No intensity or invented value for missing rows. |
| Home, people, trackers | [Movement, fallback, overrides](LOCATION_POLICY.md) | Nearby does not guarantee representative conditions. |
| CAP alerts | [Archived and live validation](CAP_PILOT.md) | Countrywide, no notifications. |

## Post-Launch Replay

Nov 23 snapshot: **8,087 completed requests**. Replayed 123 AWS batches and 1,640 chart polls. All eight initial stations had current temperatures except eight retained 3470 polls. Charts: 1,400 available, 205 empty, 35 expired in a **single** shared event.

At 1474, request 3292 (02:19 UTC) supplied a revision; 6591 (06:34) returned unchanged content; 6780 (06:49) recovered with changed values. [The full response fixture](../tests/fixtures/post-launch-forecast-expiry.json) reproduces that distinction through HA.

## Legacy Issue Review

| Legacy issue | Rewrite behavior |
| --- | --- |
| [#2: registry and issue URL](https://github.com/hakong/vedur-is-home-assistant/issues/2) | HA manages the registry from `DeviceInfo`; corrected repository URL. |
| [#4: rain units and gaps](https://github.com/hakong/vedur-is-home-assistant/issues/4) | Completed-hour mm, explicit start/end, 90-minute expiry. Not an intensity sensor or continuous promise. |
| [#5: sunny at night](https://github.com/hakong/vedur-is-home-assistant/issues/5) | `ClearSkyNight → clear-night`; no clock-hour guess. A forecast is never written as an observation. |
| [#9: pressure class](https://github.com/hakong/vedur-is-home-assistant/issues/9) | Separate sea-level and station-level atmospheric-pressure sensors, native hPa. |
| [#10: website API moved](https://github.com/hakong/vedur-is-home-assistant/issues/10) | Chart and rain use `www.vedur.is`; AWS and CAP use `api.vedur.is`. |

**Reykjavík rain:** 1,681 direct `stationId=1470` detail requests returned a JSON 404. Website lookup 1 returned rows from instrument 1470; all 177 comparable hours matched the table, including 65 wet. Requests 14961 and 14998 both give **0.3 mm** for Nov 23 at 16:00 UTC. Use the website route, not a nearby station.

## SYNOP Observed Conditions

Use the original staffed report time. A website row repeated Reykjavík's 06:00 icon at 07:00. Explicit SYNOP weather codes and zero cloud cover can establish conditions; the station's coordinates and observation time distinguish sunny from clear night. Missing reports are not inferred from temperature or wind.

For the weather display only, a nearby-in-time forecast icon can fill the gap **with its source and time visible**. See [condition sources](HA_PRESENTATION.md).
