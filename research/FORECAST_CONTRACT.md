# Forecast Source and Field Contract

Use the website's [station chart](https://www.vedur.is/api/forecasts/highChart/?stationId=1474). Keep provider timestamps, model labels, and original values. [Current HA presentation](HA_PRESENTATION.md) supersedes the early hourly-only limit.

| Evidence from the archive | What to do |
| --- | --- |
| 256,809 identical `today` / `nextDays` overlaps | Collapse exact duplicates. Reject conflicting points. |
| Requests 47 → 244: same time and `ig`, but `LightRain → Overcast`, pressure `1025 → 1026` | Reparse full responses. Model labels are not run IDs. |
| Request 47: 18:00 `ig` → 21:00 `ecm-is` | Keep real 1/3/6-hour timestamps; don't interpolate. |
| 343,545 sampled ECM humidity points were null | Omit that field, not the rest of the point. Don't calculate humidity from dew point. |
| Request 23765, station 6222: `windSpeed=0, windDirection=-99` | Keep zero speed; omit bearing. |
| Request 47 had `LightRain` with zero rain amount; 4300 had `ClearSkyNight` | Keep explicit icons independent of numerical fields. Unknown codes stay unknown. |
| Station 3470: 827 empty replies, then 181 populated | Don't equate empty data with permanent lack of forecasts. |

**Units:** °C, m/s, degrees, %, hPa, and [verified interval amounts in mm](FORECAST_PRECIPITATION.md). Offset-free times follow the source's UTC convention. Pressure is labeled hPa without claiming a reference level. No issuance time, gust, or probability is supplied.

**Not drop-in substitutes:** The website batch endpoint has a sparse series and mostly noon points (not daily highs or lows). XML `W` lacks the website icon's explicit day/night distinction. Neither fills missing chart values.

[Exact condition mapping](../custom_components/vedur_is/forecast.py) · [Parser and cache](FORECAST_PARSER.md) · [HA weather contract](https://contributors.home-assistant.io/core/entities/weather/).

## Optional native daily summaries

Both views share one [station request](https://www.vedur.is/api/forecasts/station/?stationId=1474). Check station ID and UTC dates.

| View | Source |
| --- | --- |
| Daily | High, low, noon wind and `iconsByTime["12"]` |
| Twice daily | 12:00 and next 00:00 from `hourlyForecasts`, with their own icons. Skip past or missing points. |
| Daily rain | Provider total only. Require a full UTC day with amounts matching within 0.1 mm. |

Rain intervals must stay the same or widen (1/3/6 hours). Require repeated first and last steps: a single wide gap at midnight could mean missing rows.

[Partial day](../tests/fixtures/forecast-page-evidence.json) · [Captured examples](../tests/fixtures/station-outlook.json) · [Rain intervals](FORECAST_PRECIPITATION.md)
