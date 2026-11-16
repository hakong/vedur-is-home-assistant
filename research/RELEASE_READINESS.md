# Milestone 9: release readiness

Initial audit, November 16, 2026. This is a bounded pilot, **not ready to replace
production**. Passing backend tests does not establish card compatibility, current
upstream reliability or safe migration.

| Gate | Evidence / finding | Remaining work |
| --- | --- | --- |
| Measurement meaning | Eight reviewed fields; independent age/quality; no field filling | Keep four-station admission; broader coverage requires evidence |
| Forecast meaning | Separate hourly product; known preceding-hour rain amounts only | Keep current condition/temperature unknown; no observed rain or daily totals |
| HA units | Fixed-entity tests plus new location sharing, movement and reload tests | Browser check labels and rounding; test supported HA versions explicitly |
| Rejected values | Fixed diagnostics were clearer than location diagnostics; corrected in 9A | Verify rejection explanation is understandable in HA |
| Location lifecycle | Move, fallback, stale data, cancellation and reload regressions | Browser workflow and sustained pilot; source-ID renames still require recreation |
| CAP alerts | Captured messages and controlled lifecycle/failure tests; initial live demonstration | Sustained check; countrywide only, no safety-notification claim |
| Browser/cards | New forecast/location entities have no browser acceptance evidence | Test desktop/mobile stock cards and forecast dialog, including healthy `unknown`, missing and expired states |
| Live validation | Older isolated observation/CAP pilot exists; forecasts/locations not deployed | Agree scope and acceptance criteria, then explicitly authorize persistent pilot changes |
| Compatibility/package | Tests pinned to HA 2026.11.0; development version; no CI workflow or LICENSE file in this branch | Establish minimum HA version, packaging checks, CI, and restore/review applicable licensing before distribution |
| Migration/rollback | Production entry data rejected; research entity IDs differ; no migration implemented | Review explicit transition, history/dashboard impact, backup and rollback; no in-place HACS upgrade yet |
| Privacy/attribution | Unofficial notice retained; location coordinates not stored/exposed by these entities | Selected station and source entity IDs reveal approximate location; redact any future exported diagnostics |

## 9A: presentation and units

Reproduced: a location humidity sensor rejected a synthetic 101% reading correctly,
but displayed empty quality flags and omitted the rejected value/time from its
selection diagnostic. Conflicting wind direction also lost its raw context.
Location entities now use the fixed-station quality presentation helper. Rejected
data is explicitly labelled, not substituted into the sensor value; diagnostics
include native units so display conversions cannot reinterpret raw evidence.
Rejection evidence survives a later fetch failure and clears on valid recovery.

New tests also verify per-entity Celsius/Fahrenheit, m/s/km/h and mm/inch choices,
without mutating a shared coordinator or generating extra requests. Observation
preferences survive movement and reload; forecast preferences survive reload
while another consumer owns the same product. Unknown precipitation stays omitted.
These use real HA registry/actions with captured inputs and synthetic faults/moves.

Verification: **356 tests pass** in offline HA 2026.11.0, including four new
regressions. Changed Python passes Ruff and formatting checks. Existing
HA/research resource warnings remain; no browser or new live validation claimed.

## Next bounded task

9B: disposable browser acceptance with public test coordinates and controlled
responses. Check setup/reconfigure, stock hourly forecasts, separate measured
sensors, quality/expiry diagnostics and desktop/mobile layouts. Record failures
before proposing any new presentation layer. Existing production and the running
pilot remain untouched. Afterwards agree a sustained live pilot: duration alone
is insufficient without freshness transitions, failures/recovery and raw-to-HA
comparisons. No release or production migration is authorized by this document.
