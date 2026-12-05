# What Home Assistant Shows

| Item | Meaning | Source |
| --- | --- | --- |
| Temperature, humidity, dew point | °C, %, °C | Official AWS |
| Wind, gust, bearing | m/s, m/s, degrees | Official AWS |
| Sea-level / station-level pressure | Separate hPa values | Official AWS |
| Hourly rain | mm over one completed clock hour | Website detail; six verified readings |
| Observed condition | Published weather code or clear sky from a fresh staffed report | Official SYNOP |
| Forecast and fallback display icon | Original forecast valid time and provider icon | Website chart |
| Alert counts | Active and upcoming, countrywide | Official CAP |

**Current weather icon:** Prefer a fresh staffed report where available. Otherwise show the nearest usable forecast icon within one hour of now. Report condition source and time. No matching icon means unknown; the measured-condition sensor does not take the forecast.

## Freshness and Retention

| Example | What you see |
| --- | --- |
| Temperature 5.2 °C from 13:00, fetched 13:03 | 5.2 °C, observed at 13:00 |
| Timeout at 13:08, or a newer row with null | Same value briefly; original time and expiry don't move |
| No newer value at the deadline | Unavailable, even during a hung request |
| Successful response with no reading and no retained value | Unknown, not zero |
| Same-time correction or withdrawal | Replace or withdraw; never renew the time |

Default measurement expiry is 30 minutes. A reliably slower cadence can extend it to at most 70 minutes. Small clock skew is tagged; large future offsets and older replacement rows are rejected. See [observation cases](TEMPERATURE_PILOT.md) and [dynamic locations](LOCATION_POLICY.md).

## Mixed Forecast Steps

Return original 1/3/6-hour times from `weather.get_forecasts` with type `hourly`, and from the one-off location action. Compare **`datetime`**, not array position, in automations. No hourly interpolation, probability, daily, or twice-daily forecast.

Forecast rain has its own [interval rules](FORECAST_PRECIPITATION.md); measured rain is a separate entity. Fixed numeric measurements have long-term statistics where appropriate. A moving sensor does not aggregate different stations as one instrument, and per-hour rain is not a lifetime counter.
