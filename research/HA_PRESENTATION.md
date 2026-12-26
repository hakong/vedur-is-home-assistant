# What Home Assistant Shows

| Item | Meaning | Source |
| --- | --- | --- |
| Temperature, humidity, dew point | °C, %, °C | Official AWS |
| Wind, gust, bearing | m/s, m/s, degrees | Official AWS |
| Sea-level / station-level pressure | Separate hPa values | Official AWS |
| Hourly rain | mm over one completed clock hour | Website detail; six verified readings |
| Forecast and display icon | Original forecast valid time and provider icon | Website chart |
| Alert counts | Active and upcoming, countrywide | Official CAP |

**Current weather icon:** Use the selected forecast's usable icon closest to now, within one hour. Report its source and valid time. No matching icon means unknown. Staffed condition sensors were dropped from normal location setup: the reports are sparse, frequently unusable, and shouldn't be mistaken for current measurements.

## Freshness and Retention

| Example | What you see |
| --- | --- |
| Temperature 5.2 °C from 13:00, fetched 13:03 | 5.2 °C, observed at 13:00 |
| Timeout at 13:08, or a newer row with null | Same value briefly; original time and expiry don't move |
| No newer value at the deadline | Unavailable, even during a hung request |
| Successful response with no reading and no retained value | Unknown, not zero |
| Same-time correction or withdrawal | Replace or withdraw; never renew the time |

Default measurement expiry is 30 minutes. A reliably slower cadence can extend it to at most 70 minutes. Small clock skew is tagged; large future offsets and older replacement rows are rejected. See [observation cases](https://github.com/hakong/vedur-is-home-assistant/blob/v0.2.1/research/TEMPERATURE_PILOT.md) and [dynamic locations](LOCATION_POLICY.md).

## Mixed Forecast Steps

Return original 1/3/6-hour times from `weather.get_forecasts` with type `hourly`, and from the one-off location action. Compare **`datetime`**, not array position, in automations. No hourly interpolation or probability.

[Daily and twice daily](../docs/usage.md#daily-and-twice-daily-forecasts) use the website's `station` response. Across 53,641 future-day records in 7,663 archived page responses, the daily wind matched noon, and the four icons matched their timestamps. HA gets the noon icon for daily and the actual noon/midnight points for twice daily. [Urriðaholt sample](../tests/fixtures/station-outlook.json).

Forecast rain has its own [interval rules](FORECAST_PRECIPITATION.md); measured rain is a separate entity. Numeric measurements support long-term statistics. For a person or tracker, the series describes weather along their path, not a single station. Individual hourly rain amounts are not accumulated into statistics.
