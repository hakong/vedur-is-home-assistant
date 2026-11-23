# Milestone 9: release readiness

Initial audit, November 16, 2026. This is a bounded pilot, **not ready to replace
production**. Passing backend tests does not establish card compatibility, current
upstream reliability or safe migration.

November 17 priority update: further UI acceptance is deferred while milestones
2-7 receive expanded core validation. The [36-station final-campaign replay](OBSERVATION_COVERAGE.md)
does not change the four-station runtime admission or constitute release approval.
Subsequent [individual-query checks and location regressions](STATION_ADMISSION.md)
admit four more observation stations (eight total), with expiry unchanged and
forecast admission still separate (five stations).

| Gate | Evidence / finding | Remaining work |
| --- | --- | --- |
| Measurement meaning | Eight reviewed fields at eight admitted stations; independent age/quality; no field filling | Further stations require evidence; slower-station policy remains deferred |
| Forecast meaning | Separate hourly product; known preceding-hour rain amounts only | Keep current condition/temperature unknown; no observed rain or daily totals |
| HA units | Fixed-entity tests plus new location sharing, movement and reload tests | Browser check labels and rounding; test supported HA versions explicitly |
| Rejected values | Fixed diagnostics were clearer than location diagnostics; corrected in 9A | Verify rejection explanation is understandable in HA |
| Location lifecycle | Move, fallback, stale data, cancellation and reload regressions | Browser workflow and sustained pilot; source-ID renames still require recreation |
| CAP alerts | Captured messages and controlled lifecycle/failure tests; initial live demonstration | Sustained check; countrywide only, no safety-notification claim |
| Browser/cards | Disposable desktop/mobile-width Chromium checks below | Setup/reconfigure UI, expanded diagnostic attributes, actual mobile app and other HA versions still need acceptance |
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

## 9B: stock-card browser acceptance

Disposable HA 2026.11.0 / frontend 20261028.4, Chromium 156, desktop 1440x1100
and mobile emulation 390x844. This is not an Android/iOS companion-app test.
`tests/browser_fixture.py` uses captured numerical rows with explicitly shifted
timestamps and synthetic repeated hourly points, public station coordinates,
loopback fake APIs and generated local-only credentials. It does not prove live
API freshness. `tests/browser_acceptance.py` drives the actual frontend using
system ChromeDriver; no third-party card or new frontend is introduced.
All scripted browser cases pass, with no JavaScript console errors in the final
run. The separate offline backend suite remains **356 passing tests**; existing
HA/research resource warnings remain. Changed Python passes Ruff and formatting.

| Case | Expected presentation / finding |
| --- | --- |
| Healthy forecast | Stock hourly card works with `show_current: false`; action and browser subscription agree, including unknown first rain interval and subsequent 0.2 mm |
| Current header | Default card/dialog say `Unknown` because no current condition is supplied; dialog still shows forecasts and explanatory attribution |
| Short horizon | HA hides lists with only one/two points, even though the action/subscription contain them; do not manufacture extra points to bypass this |
| Measurements | Separate Celsius, percent, m/s, degrees and hPa values; no forecast temperature presented as measured |
| Rejected data | Synthetic 101% humidity and conflicting direction become unknown; valid temperature/speed remain; rejection evidence reaches browser state attributes |
| Expiry / missing location | Cards and sensors become unavailable; forecast subscription clears; selection diagnostics distinguish no usable candidate from invalid location |
| Recovery / reload | New valid responses restore displays without a dashboard reload; identities survive integration reload |
| Reload waiting | Final-owner unload discards samples but preserves cooldown, so reload initially shows unavailable; harness explicitly forces the next fake poll, not elapsed-time validation |
| Browser lifecycle | Cache-disabled reload, mobile-width cold load, explicit WebSocket disconnect/reconnect and latency-limited reload |

The short-list limit is in HA's
[`getForecast` helper](https://github.com/home-assistant/frontend/blob/20261028.4/src/data/weather.ts),
which requires more than two points. The first two-row fixture exposed this;
an eight-point synthetic fixture confirms that `unknown` current condition is
**not** what prevents forecast rendering. Keep the API output truthful. For a
dashboard, recommend a stock hourly card with `show_current: false` beside the
observation sensors. The dialog's `Unknown` header remains a presentation caveat.

Screenshots and the non-secret browser summary stay locally under ignored
`data/browser-acceptance/`. Start a fresh disposable fixture for a run: its clocks
are synthetic and cached values deliberately expire across long pauses. The
fixture requires container ports 8123/8099 published only to host loopback
8137/8138 and that ignored output directory mounted at `/output`; source is
mounted read-only at `/work`. Run `python -m tests.browser_fixture` in that
container and `python -m tests.browser_acceptance` from the repository on the host.
Generated credentials are removed on clean fixture shutdown. Persistent pilot,
production and collector are not changed.

## Next bounded task

The [backend review](CORE_READINESS.md) is complete. The next gate is a sustained
isolated live pilot of fixed measurements, hourly forecasts, opted-in locations
and countrywide CAP. Use reviewed stations with different field coverage and test
movement with known public coordinates. Compare HA values, units, valid times and
original sources directly against provider responses.

Capture normal updates, delayed fields, expiry and recovery. Track any repeated
successful forecast checks that leave hourly content unchanged across the expiry
threshold. Use the offline regressions for rare faults that do not occur during
the pilot; elapsed time alone is not an acceptance criterion.

Browser setup/reconfigure and expanded attribute inspection remain deferred.
Compatibility, packaging, migration and rollback gates are still open.
Persistent-pilot deployment, production changes and release require explicit approval.
