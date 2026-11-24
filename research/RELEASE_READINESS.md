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
| Browser/cards | Stock cards, setup and station changes checked in disposable desktop/mobile-width Chromium | Native companion apps and expanded diagnostics still need acceptance |
| Live validation | Six-hour isolated run passed the bounded raw-to-HA audit | No live incident or active CAP warning occurred in this run; persistent pilot changes require approval |
| Compatibility/package | 427 offline tests pass on HA 2026.10.0 and 2026.11.0 | Packaging checks, CI, branding and licensing before distribution |
| Migration/rollback | Legacy entry rejected; offline restore from the previous tag preserves renamed IDs and Recorder history | No in-place HACS migration or production backup restore tested |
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

## 9C: live smoke and upgrade boundary

November 23: the [disposable live harness](live_pilot.py) starts fresh HA storage
without an inbound port or production mount. It uses public test coordinates,
normal config flows and unmodified provider URLs, request schedules and clocks.
It saves HA states and decoded bodies from the actual requests, without duplicate
comparison polls. In HA 2026.11.0 a 20-second run loaded eight entries and 89
entities. Urriðaholt's raw 12:30 values matched HA (7.1°C, 8.5 m/s, 1000.11 hPa);
Bakkagerði's missing wind stayed unknown. All 69 Urriðaholt hourly temperatures
matched their valid-time source rows; Blönduvirkjun returned no forecast. The
synthetic person and tracker moved to public Akureyri and Reykjavík coordinates
and selected the expected observation stations. CAP's HTTP 204 remained healthy.
Evidence is in ignored `data/2026-11-23-parallel-review/live-smoke/`.

Run `python -m research.live_pilot --output OUTPUT --seconds 21600 --sample-every
60` in an isolated HA container with `/work` read-only and public API egress.
The smoke test does not replace that longer run or prove warning delivery.

**Compatibility:** HA 2026.10.0 is the oldest tested version, not a claim that
all older versions fail. `hacs.json` records that floor using the
[HACS minimum-version key](https://www.hacs.xyz/docs/publish/start/#hacsjson).
All 419 offline tests pass on both HA 2026.10.0 and 2026.11.0.
Current development metadata is not a release. Branding/rights, licensing and
distribution CI remain open; see [HACS requirements](https://www.hacs.xyz/docs/publish/integration/).

**Rollback:** Do not install this branch over the legacy release. Both use the
same domain but different registry identities and semantics (legacy `weather.home`
includes current conditions; the rewrite's weather entity is forecast-only).
Protect the HA configuration, registries, dashboards, and recorder database in a
[verified backup](https://www.home-assistant.io/common-tasks/general/backups/)
and retain the exact previous integration release. A future migration must test
identity mappings for each source/field and leave existing history alone where
meaning changes. To roll back after a real trial, restore the matching earlier
integration and config/database snapshot together, then check the original
entity IDs, dashboard references and recorder queries. A synthetic storage test
and the [offline rollback drill](#9e-tagged-rollback-drill) exercise this
boundary without touching production.

## 9D: sustained isolated pilot

Started November 23 at 18:20 UTC on HA 2026.11.0, container `vedur-live-20261123`.
The disposable run ends around November 24 at 00:20 UTC. No inbound port,
production configuration, runtime policy change, or automatic restart. Evidence
is in ignored `data/2026-11-23-sustained-pilot/run/`. Replay it with
`python -m research.check_live_pilot DIRECTORY`. The checker compares returned
state values with already received same-station observation rows and forecast
points, reports expiry/receipt mismatches and separates unavailable forecast
service calls from genuine errors. It can run on an incomplete capture.

Completed November 24 at 00:20 UTC. The expanded replay checked 361 snapshots,
11,897 displayed observation values across all eight fields (six stations polled)
and the values, icons and omitted fields of 98,754 returned hourly points across
three selected forecast locations. These are repeated samples, not distinct
measurements or forecasts. No checked value, unit, age or source mismatch was
found.

| Case | Result |
| --- | --- |
| Observation gap and recovery | Reykjavík (1470) returned null dew point and sea-level pressure for its 23:10 report. HA retained the 23:00 measurements with their original time, then used the completed 23:10 report when it arrived at 23:16 UTC. |
| Location moves | The synthetic person and tracker stopped showing the old location at the first sample after moving. By the next minute the person showed observation 3471 and forecast 3470; the tracker showed 1470 for both. Home stayed on 1474. |
| Empty forecast | All 24 replies for Blönduvirkjun (3229) had no forecast rows. Its 361 empty service results are expected; the other two empty results were the immediate location moves. Do not advertise 3229 as having a working forecast. |
| CAP clear feed | All 66 index polls returned HTTP 204. Both active and upcoming counts stayed zero; no live warning lifecycle was exercised. |
| Forecast refresh | No populated forecast reached its four-hour content deadline. The recorded expiry/recovery from the separate archive remains the evidence for that case. |

Accept the bounded live data gate. No transport failure, prolonged observation
expiry, or warning event occurred; the isolated regression suite covers these
cases. This run does not establish national coverage or an uptime guarantee.
All 425 tests passed on offline HA 2026.11.0 after the checker changes.

Distribution and in-place migration remain unvalidated. Persistent deployment,
production changes and release require explicit approval.

## 9E: tagged rollback drill

The [offline drill](rollback_drill.py) boots legacy `v0.1.12`
(`f346570fa6a6aa56995cf08b1f3bc3533d6638d5`) with a disposable HA configuration and
real Recorder. Weather responses are synthetic. It stops HA, copies its
configuration and history, tests the rewrite on one copy, and restores the
original code and configuration from the untouched backup in another.

Passed on HA 2026.10.0 and 2026.11.0. The rewrite refused to load the legacy
entry. The restored release kept all 21 entity IDs and unique IDs, a user's
disabled humidity sensor, and the dashboard's references to the renamed weather
and temperature entities. Recorder kept its old rows and appended 6.75°C under
the same sensor ID after the restore. HA logged Recorder shutdown timeouts in
the isolated runs, so the drill verifies persisted rows, not clean shutdown.

To reproduce, extract `custom_components/vedur_is` from that tag with
`git archive`. In a network-disabled HA test container with the rewrite mounted
read-only, run `python -m research.rollback_drill --legacy-component LEGACY_DIR
--output NEW_DIR`. The output contains disposable configs, a backup, and
`summary.json`; keep it outside Git. This does not exercise HA's backup import,
HACS transport, long-term statistics or a production migration.

## 9F: setup and reconfiguration

November 24: Chromium on HA 2026.10.0 and 2026.11.0 passed the stock Add
Integration flow for fixed observations, a fixed forecast, Home with automatic
station selection, and Iceland-wide weather alerts. At 390 pixels wide, a
cache-disabled load allowed changing Home's stations independently.
All 11 existing Home entities kept their IDs. A duplicate Home setup showed an
error and did not add a second entry. Provider responses are offline fixtures,
not a live API or native companion-app test.
The 9B stock-card checks also passed again on 2026.11.0. All 427 offline tests
passed on both HA versions.

The first browser run exposed a real fault: changing overrides fully reloaded
Home, discarded readings already held for the new station, and left it waiting
until the next allowed poll. Changes now apply in place and reuse eligible
stations without resetting their age or polling them again. An out-of-range
override still shows unavailable and does not interrupt the other product.

Setup and service titles use normal product wording; there is no registry or
storage rename. The forecast picker no longer offers Blönduvirkjun (3229),
whose upstream forecast was consistently empty in the archive and live run.
Its observations remain supported. Four forecast locations remain selectable.

Run the disposable browser fixture described in 9B with `--setup` and then
`python -m tests.browser_setup_acceptance`. Keep screenshots and the setup
summary under ignored `data/browser-acceptance/`. Migration and packaging are
the next release gates.
