# Basic Observations: First Four Stations

These four stations cover eight measurements in the HTTP and Home Assistant tests. They aren't a list of supported stations.

| Station | What it tested |
| --- | --- |
| 1474 Urriðaholt (IMO) | Normal reporting, outages, and ambiguous calm bearings |
| 31475 Kauptún (Vegagerðin) | Humidity over 100%, sparse dew point, and no pressure |
| 3470 Akureyri police station (IMO) | Fields arriving in stages at the same timestamp |
| 3229 Blönduvirkjun (Landsvirkjun) | Useful wind readings without gusts |

```text
AWS ten-minute response -> validate each field independently
 -> retain a recent valid reading briefly -> expire at its own deadline
 -> publish value, source observation time, and quality in HA
```

- Native units: °C, %, m/s, degrees, and hPa. Keep sea-level and station-level pressure separate.
- No borrowing values from another field, station, or forecast.
- [Replayed 3,022 archived polls](replay_basic_observations.py) over all eight fields. At 1474, temperature expired in 22 sampled polls and bearing was rejected in 70.
- [HTTP-to-HA tests](../tests/test_temperature_runtime.py) cover original responses, quality, expiry, corrections, units, reload, and restart.
- See [humidity](MOISTURE_CONTRACT.md), [wind](WIND_CONTRACT.md), [pressure](PRESSURE_CONTRACT.md), and the [later coverage review](OBSERVATION_COVERAGE.md).
