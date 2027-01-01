# Forecast Parsing and Cache

```text
station chart -> validate and deduplicate -> sort by UTC valid time
 -> expose usable fields -> serve original point times
```

| Clock | Purpose |
| --- | --- |
| Last valid check | Goes stale after 60 minutes without a successful check. Transport failure is not an empty forecast. |
| Last changed content | Diagnostic, not an expiry deadline or model issue time. An unchanged usable reply still confirms delivery. |
| Each point's valid time | Drop elapsed points. A usable forecast must include a point within the next hour, with two minutes of tolerance. |

- Empty replies withdraw availability. Duplicate conflicts and malformed responses are not new valid data.
- Numeric zero and a present rain interval are distinct from null or an unverified interval. Forecast icons are exact code translations.
- Historical replay: 1474 and 31475 available in 1,008/1,008 polls each; 3470 in 181; 3229 in none.
- A clock correction can't restore expired points. A new valid reply resets the forecast clock.

[Cache code](../custom_components/vedur_is/forecast.py) · [Horizon](FORECAST_HORIZON.md) · [HTTP tests](../tests/test_forecast_runtime.py)
