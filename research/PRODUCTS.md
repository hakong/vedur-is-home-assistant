# Data sources

| HA feature | Host | Path |
| --- | --- | --- |
| Observation stations | `api.vedur.is` | `/weather/stations` |
| Measurements and picker hints | `api.vedur.is` | `/weather/observations/aws/10min/latest` |
| [Measured rain](RAIN_COMPARISON.md) | `api.vedur.is` | `/weather/observations/aws/hour` |
| Warnings | `api.vedur.is` | `/cap/capbroker/active/category/Met` and message details |
| Forecast sites | `www.vedur.is` | `/api/map/forecast/boundary/` |
| Hourly forecasts and current icon | `www.vedur.is` | `/api/forecasts/highChart/` |
| Optional daily and twice-daily forecasts | `www.vedur.is` | `/api/forecasts/station/` |

**Research only:** website observations, staffed reports (SYNOP), raw gauges, RODEO, batch forecasts and legacy XML. None fill gaps in the readings above.

[Weather schema](https://api.vedur.is/weather/openapi.json) · [CAP schema](https://api.vedur.is/cap/openapi.json) · [Why these sources](SOURCE_STRATEGY.md) · [Example replies](API_QUIRKS.md#concrete-requests-and-responses)
