# Wind in HA

- Mean speed and gust: **m/s**, preserved independently, including real zero.
- Bearing: **degrees**. Calm or inconsistent direction data makes the bearing unknown, not the speed.
- Preserve observation time and documented averaging periods; don't invent interval boundaries.
- [Captured wind responses](../tests/fixtures/wind-evidence.json) drive HTTP-to-HA tests for delayed fields, bearing conflicts, zero speed, expiry, reload, and unit conversion.
- See the [measurement definitions and examples](WIND_CONTRACT.md).
