# Two Kinds of Pressure

| Official AWS field | What it means | HA entity |
| --- | --- | --- |
| `p` | Pressure adjusted to sea level, hPa | Sea-level pressure |
| `ps` | One-minute mean at the instrument's elevation, hPa | Station-level pressure |

Keep them separate. Never fill one from the other, convert by elevation, or relabel a missing reading.

- **1474:** Both fields numeric in all 3,021 successful archived polls.
- **3470:** 209 null polls per field, followed by 103 late null-to-value transitions at unchanged timestamps.
- **31475:** Neither was numeric in this sample; temperature and wind still worked.
- **5960:** One actual row had `p=998.84` and `ps=928.68` hPa ([response](STATION_ADMISSION.md)).
- HA uses the [atmospheric-pressure device class](https://contributors.home-assistant.io/core/entities/sensor/), default hPa. Non-numeric, non-finite, or non-positive values are rejected, not corrected.
