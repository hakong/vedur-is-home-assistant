# Humidity and Dew Point in HA

| Entity | Native unit | Display precision |
| --- | --- | --- |
| Humidity | % | 0 decimals |
| Dew point | °C | 1 decimal |

- Each field has its own observation time and data status.
- Kauptún's reported **101%** is not clamped to 100%. The state is unknown and quality diagnostics retain the raw value.
- Missing dew point is not calculated from humidity and temperature.
- [Captured excerpts](../tests/fixtures/moisture-evidence.json) run through real HTTP to HA. Tests cover late values, revisions, expiry, invalid types, and recovery after a stalled request.
- [Field contract and archive counts](MOISTURE_CONTRACT.md).
