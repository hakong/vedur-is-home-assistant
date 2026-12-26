# API Product Catalogue

One provider can publish several products with different meanings. A matching field name is not a contract.

| Host / product | Endpoint | Use in the rewrite |
| --- | --- | --- |
| Official weather metadata | `/stations`, `/stations/{id}`, `/parameters`, `/capabilities` (under `/weather`) | Identity, coordinates, owner, and measurement definitions. Active is not necessarily reporting. |
| Official processed AWS | `/weather/observations/aws/10min/latest` | Basic observations. Validate field values and age separately. |
| Official hourly history | `/weather/observations/aws/hour` | Measured rain. Match exact completed hour and require numeric `r` plus six measurements. `hour/latest` can already point to the next hour. |
| Official staffed | `/weather/observations/synop/latest` | Observed condition with original report time. Coded visibility and cloud products are not generic HA conditions. |
| Official raw, cloud, and radio | `/weather/observations/aws/raw/10min`, `/aws/raw/cloud/1min`, `/radio` under observations | Not runtime inputs. Raw counters, cloud codes, and upper-air data are different products. |
| Official WIGOS / EDR | `/rodeo/*` | Discovery explored; not a coverage-equivalent replacement. |
| Website forecast map | `/api/map/forecast/boundary/` | Forecast discovery only. An omitted map marker isn't a failed fixed station. |
| Website observation products | `/api/observations/{latest,observationStations,detailsByHour}/` | Research only. No fallback for official measurements. |
| Website forecast products | `/api/forecasts/{highChart,forecastStations,station}/` | Chart for hourly points and current icon. Station for optional daily forecasts and noon/midnight snapshots. Batch is not used. |
| Legacy XML | `type=obs`, `type=forec`, `type=forec-info`, `type=txt` | Comparison/documentation only; not a runtime fallback. |
| Official CAP | `/cap/capbroker/active/category/Met` and full message detail | Runtime alerts. History, regions, and other feeds are comparison/discovery only. |

**Hosts:** AWS, SYNOP and CAP on `api.vedur.is`; website products on `www.vedur.is`; XML on `xmlweather.vedur.is`. [Weather schema](https://api.vedur.is/weather/openapi.json) · [CAP schema](https://api.vedur.is/cap/openapi.json) · [XML guide](https://eldri.vedur.is/media/vedurstofan/XMLthjonusta.pdf).

See [source comparisons](SOURCE_STRATEGY.md), [real responses](API_QUIRKS.md#concrete-requests-and-responses), and [website cutover](WEBSITE_LAUNCH.md).
