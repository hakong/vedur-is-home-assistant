# First Forecast Acceptance

The initial build proved that recorded chart responses could become HA `weather.get_forecasts` results without changing their numbers or timestamps.

| Tested | Expected result |
| --- | --- |
| Real station forecast, clear-sky night, wind, temperature | Native values and explicit provider icon; no fixed clock-hour sunrise rule |
| Missing model fields or empty station response | Omit the field or withdraw the forecast; no XML or nearby fill |
| Timeout or malformed result | Keep only within independent check/content age limits |
| Reload, reuse, or unit changes | Shared requests; unchanged timestamps; HA performs unit conversion |

**Changed since this build:** Coarser points now ship with their original times. Forecast pressure and a provenance-labeled display icon were added, alongside separately validated observed rain. No daily summaries or precipitation probability are inferred.

[Current HA behavior](HA_PRESENTATION.md) · [Horizon evidence](FORECAST_HORIZON.md) · [Rain intervals](FORECAST_PRECIPITATION.md).
