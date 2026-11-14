# Milestone 6B: humidity and dew-point pilot

November 14, 2026. Implements the [6A contract](MOISTURE_CONTRACT.md) only at
station 1474. Production and the collector are unchanged.

| Field | Value entity | Diagnostics | Native unit / HA class |
| --- | --- | --- | --- |
| `rh` | Humidity | Humidity observation time; humidity data status | % / humidity |
| `td` | Dew point | Dew point observation time; dew point data status | Celsius / temperature |

The existing temperature entities keep their unique IDs. All nine observation
entities share one request, request gate and transport outcome. The unchanged
`/observations/aws/10min/latest?parameters=basic&station_id=1474` request was
checked live: the 10:40 UTC record included `rh: 72` and `td: -8.79` alongside
`t: -4.5`. No additional source or field filling is introduced.

Each field has independent sample storage, source time, revision handling and
expiry. At this station, the existing 20-minute current / 30-minute expiry policy
and two-minute skew tolerance apply separately. New temperature cannot refresh
old humidity. A shared timer handles the earliest field transition, even during
a stalled request. Retained samples keep their original time and flags.

Out-of-range humidity produces an **unknown** measurement and `quality_rejected`
status, with the original value, timestamp and `humidity_outside_nominal_range`
flag on its status sensor. It neither clamps the value nor retains an older
nominal measurement over it. A valid revision can recover; fetch errors do not
resurrect the previous value. Ordinary null/missing values retain the established
temperature policy, including withdrawal on an explicit same-time null.

Dew point above valid temperature in the same source row remains visible with
`dew_point_above_temperature`; no calculation or comparison with cached
temperature is made. Celsius-to-Fahrenheit conversion is delegated to HA and
respects per-entity overrides. Long-term statistics remain disabled. Source field
and one-minute averaging duration are exposed; exact window boundaries remain
unknown and are not invented.

## Validation

The real HTTP-to-HA tests replay [archived excerpts](../tests/fixtures/moisture-evidence.json):
1474's values, 3470's late null-to-number transition and 31475's 101% humidity.
For non-1474 cases only the station ID is remapped to exercise the fixed pilot;
measurement values and times remain unchanged. This is not new station admission.
Synthetic tests cover independent expiry, absent/invalid fields, withdrawal,
revisions, old/future rows, zero/negative values, same-row quality flags, stalled
requests, request sharing, restart/reload and HA unit overrides. These are selected
regressions, not an exhaustive Cartesian product of every API failure.

Validation: **165 tests passed** in pinned HA 2026.11.0 with external networking
disabled; Ruff passed. Existing research SQLite and HA framework resource warnings
remain. Live pilot verification at 10:52 UTC matched the independently queried
10:50 UTC source record: temperature -4.7 C, humidity 73%, dew point -8.8 C.
All three had `current` status and their original source timestamp. CAP remained
current alongside the observations. This is an initial check, not sustained
validation of broader station coverage.

Next bounded task: wind/gust/direction evidence and contract study (6C), not a
blanket expansion of stations or measurement fields.
