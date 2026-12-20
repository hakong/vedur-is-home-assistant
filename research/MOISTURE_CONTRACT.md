# Humidity and Dew Point

Both use the official AWS ten-minute product. Validate and expire them separately, even when they share an observation row.

| Field | Meaning | Accept |
| --- | --- | --- |
| `rh` | One-minute mean relative humidity, % | Finite number from 0 to 100 inclusive |
| `td` | One-minute mean dew point, °C | Finite number at or above absolute zero; negative values are normal |

| Archived case | What it established |
| --- | --- |
| 1474 | Both fields numeric in 3,021 polls; p95 sampled age 9.03 min, max 69 min |
| 31475 | 101% humidity is real upstream output; 48 dew-point nulls despite numeric humidity |
| 3470 | 103 late values per field at unchanged timestamps |
| 2862 | Median source step 30 min; p95 sampled age 34 min |
| 2693 | Omitted in 1,620 polls; a returned observation could be almost 24 hours old |

- Don't cap humidity to 100%, compute dew point, or borrow moisture values.
- An explicit unusable same-time revision withdraws the value; a newer missing value does not refresh the previous one.
- See [HA replay cases](https://github.com/hakong/vedur-is-home-assistant/blob/v0.2.1/research/MOISTURE_PILOT.md) and [coverage](OBSERVATION_COVERAGE.md). Poll counts include repeated readings.
