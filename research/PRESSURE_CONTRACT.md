# Milestone 6E: separate pressure reference levels

November 14, 2026. Reviewed the same 3,022 batch polls / 36 stations as the wind
study, verified archived body hashes, and implemented both pressure fields at 1474.
The [inventory](pressure-inventory.csv), [reproducible study](pressure_study.py) and
[original excerpts with request provenance](../tests/fixtures/pressure-evidence.json)
record the evidence. Poll counts include repeated responses, not uptime.

| Field | Official ten-minute definition | HA presentation |
| --- | --- | --- |
| `p` | Atmospheric pressure at sea level, hPa | Sea-level pressure; `atmospheric_pressure`; hPa default |
| `ps` | Atmospheric pressure, one-minute average at station level, hPa | Station-level pressure; `atmospheric_pressure`; hPa default |

Definitions are requests 108/109 (English/Icelandic). The hourly definitions
110/111 explicitly give one minute on the hour for both fields; the ten-minute
definition does **not** specify a period for `p`. Therefore the `p` sensor exposes
an unknown averaging period, not one borrowed from another product. Both expose
their pressure reference. The integration neither reduces station pressure to
sea level nor substitutes either field for the other. Provider sea-level pressure
is already a processed product, not a claim of direct measurement at sea level.

## Concrete results

- 20 of 36 stations supplied each field at least once. No non-positive values,
  invalid types, future dates or numeric revisions were found in this sample.
- 1474: both numeric in all 3,021 successful polls. `p` 1006.33-1029.07 hPa,
  `ps` 1001.6-1024.2 hPa. p95 age 9.03 minutes; maximum 69 minutes, which must expire.
- 3470: 209 null polls per field and 103 null-to-number transitions at unchanged
  timestamps. Request 1202 has both null at Nov 2 00:30; request 1242 later supplies
  `p:1023.55, ps:1020.4` at that same time.
- 31475: both null throughout. Do not fill Kauptun pressure from nearby Urridaholt.
- 5960 request 26113: `p:null, ps:950.0` at Nov 3 10:30. Station-level pressure
  remains useful without sea-level pressure.
- 2862 regularly has 30-minute source steps and p95 age 34 minutes. This does not
  justify applying 1474's expiry to it, or learning longer expiry from outages.

## Admission and validation

Accept finite positive JSON numbers unchanged. Non-positive pressure is explicitly
quality-rejected with raw value/time; strings, booleans and non-finite values are
invalid. No arbitrary meteorological range, guessed sentinel or elevation-based
correction is applied. This is basic validation, not instrument quality control.
Each field uses the pilot's independent 20/30-minute policy; zero is not a missing
value converted to a valid pressure. Long-term statistics remain disabled.

Both fields arrive in the existing `parameters=basic` response: live Nov 14 16:00
1474 had `p:1008.64, ps:1003.7`. No additional request or source is needed.
The [HA atmospheric-pressure class](https://contributors.home-assistant.io/core/entities/sensor/)
is tested in pinned HA 2026.11.0; this directly addresses previous issue #9.

47 focused evidence/parser/HTTP-to-HA tests passed, including captured late fields,
independent missingness/expiry, reference levels, unit conversion and synthetic
quality rejection. Existing framework resource warnings remain. This increment
does not establish universal station support or precipitation semantics.
