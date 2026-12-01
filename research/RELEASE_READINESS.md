# Milestone 9: release readiness

## 0.2.0rc1 scope

The December 1 candidate is a fresh install. The separate-domain production
comparison remains on its prior build. No public tag or HACS release is implied.

| Gate | Candidate behavior |
| --- | --- |
| Station discovery | Shared, cached provider inventories; fixed and moving setup use the same forecast directory. Candidate presence alone never makes a measurement available. |
| One entry per place | One weather entity for measured current values and the hourly forecast. Observation and forecast sources remain visible. Unknown measured conditions are not filled with forecast icons. Detailed diagnostics are opt-in. |
| Fixed place and precipitation | Prefer the selected ID, then only an unambiguous same-name match within 100 m. Rain uses the website lookup ID and records the actual measurement ID from six valid ten-minute rows. No Reykjavik-specific ID or unit conversion. |
| Refresh and reload | Same product and station can reuse a sample through reload with its original expiry. Successful unchanged forecast responses remain usable while their valid times cover the near term. |
| CAP | Supersession history expires after seven days unless the retired message is still indexed. An error remains distinct from a successful empty feed. |
| Distribution | Local brand assets, code license, minimum HA version, offline CI matrix and fresh-install instructions. A public upgrade must not silently reuse pre-rewrite entries. |

Live directory checks returned 300 automatic and eight staffed stations in the
[official active inventory](https://api.vedur.is/weather/stations?active=true),
plus 421 forecast and 249 observation locations in the website's map feeds.
These are discovery counts, not a count of usable products at every station.
[Reykjavík's forecast lookup](https://www.vedur.is/api/forecasts/highChart/?stationId=1)
returned both chart series. The [07:00 rain lookup](https://www.vedur.is/api/observations/detailsByHour/?stationId=1&hour=2026-12-01T07%3A00%3A00)
returned six explicit zero amounts for instrument 1470, from 06:10 to 07:00.

All 464 offline tests passed on HA 2026.10.0 and 2026.11.0. The ZIP built from
`e8a71b6` passed an isolated fresh install on 2026.11.0. Chromium verified station
and Home setup, measured temperature with hourly forecasts in the stock dialog,
mobile station changes, duplicate prevention, observed conditions and optional
alerts. The browser used replay fixtures. The existing five-day comparison
does not measure this candidate's uptime; native companion apps were not tested.

## Earlier comparison builds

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
| Forecast meaning | Separate hourly product; known preceding-hour rain amounts only | Keep current condition/temperature unknown; no daily totals |
| Measured precipitation | Separate completed-hour sensor at [three verified stations](RAIN_COMPARISON.md#november-27-station-admission) | Admit more stations only with matching wet and dry evidence; no rain rate |
| HA units | Fixed-entity tests plus new location sharing, movement and reload tests | Browser check labels and rounding; test supported HA versions explicitly |
| Rejected values | Fixed diagnostics were clearer than location diagnostics; corrected in 9A | Verify rejection explanation is understandable in HA |
| Location lifecycle | Move, fallback, stale data, cancellation and reload regressions | Browser workflow and sustained pilot; source-ID renames still require recreation |
| CAP alerts | Captured messages and controlled lifecycle/failure tests; initial live demonstration | Sustained check; countrywide only, no safety-notification claim |
| Browser/cards | Stock cards, setup and station changes checked in disposable desktop/mobile-width Chromium | Native companion apps and expanded diagnostics still need acceptance |
| Live validation | Six-hour isolated run passed the bounded raw-to-HA audit | No live incident or active CAP warning occurred in this run; persistent pilot changes require approval |
| Compatibility/package | 427 offline tests pass on HA 2026.10.0 and 2026.11.0 | Packaging checks, CI, branding and licensing before distribution |
| Fresh install | Legacy entries rejected without rewriting them; offline rollback verified | No in-place migration planned |
| Privacy/attribution | Unofficial notice retained; location coordinates not stored/exposed by these entities | Selected station and source entity IDs reveal approximate location; redact any future exported diagnostics |

## November 30 product review

The rewrite is a good bounded comparison build, not yet a general replacement.
Keep the source-time and interval checks; simplify what the user configures and
what we assume about the provider. No runtime or production changes in this review.

| Priority | Finding | Release direction |
| --- | --- | --- |
| Before release | [Station lists](../custom_components/vedur_is/stations.py) are pilot admission policy masquerading as product coverage: eight basic stations, six fixed forecasts but only four for locations, four rain stations and three staffed stations. A working forecast at Bakkagerdi is selectable manually but unusable by location weather. | Discover automatic and staffed stations from the official inventory and forecast candidates from the provider's forecast inventory, then assess usable replies. Both fixed and location flows should use the same product capability list. Keep bounds on nearest-station selection and don't promise every field at every station. |
| Before release | [Setup](../custom_components/vedur_is/config_flow.py) asks the user to build separate measurement, forecast, rain and condition entries for the same place. The [weather entity](../custom_components/vedur_is/weather.py) has no current fields; the stock card's `Unknown` header is a known limitation. A fixed station creates [24 enabled entities](../custom_components/vedur_is/sensor.py), including 16 time/status sensors. | Start from one place or one station. Offer normal measured current fields and forecasts in one weather entity where supported, with separate source times. Keep important measurement sensors and at most one enabled diagnostic per product; disable detailed duplicates by default. Leave the icon unknown if absent, or present a clearly labelled, optional near-term forecast icon. Keep countrywide alerts optional. |
| Before release | [Last-owner teardown](../custom_components/vedur_is/station_runtime.py) discards still-fresh observations and forecasts but preserves the polling cooldown. Reloading or leaving and immediately returning can needlessly blank data while waiting up to the normal poll interval. | Keep per-product, per-station readings through entry unload within their original deadlines. Never display a previous location's values for a new location. No restored samples after a full process restart is a reasonable first release policy. |
| Simplify | [Rain lookup](../custom_components/vedur_is/stations.py) pins a second ID for Reykjavik because the sensor is defined as station 1470. The website uses 1 and returns 1470; that is not a universal ID equivalence. | Let the rain product use the website lookup ID as its identity. Trust the provider's routing and report the returned station ID as provenance; reject mixed IDs, duplicate/missing times and invalid amounts. Keep the proven completed-hour semantics, not a global translation or station-specific units. If an entity instead promises instrument 1470 specifically, identity validation remains necessary. |
| Simplify | [Forecast cache](../custom_components/vedur_is/forecast.py) treats four hours of unchanged values as expiry, even though no model issue time is supplied. Replay of 4,620 polls for the six fixed sites (November 22-30) reproduced one shared round with all six blanked despite successful replies, requests 6590-6607. | Base display on recent successful delivery and valid forecast times. Keep unchanged content as a diagnostic, not a second expiry rule standing in for an unknown model run time. No invented hourly steps or daily totals. |
| Before tagging | The README is out of date about rain coverage; this tree still has a development manifest, no tracked code license or release CI, and an intentional fresh-install boundary. The live side-by-side package is older than this tree. | Document scope and uninstall/reinstall consequences, add license and lean HA CI, then run a packaged fresh-install and dashboard smoke on the exact candidate. Do not ship a normal HACS upgrade that surprises existing users with unsupported legacy config entries. |

Also fix the CAP retirement set's [lifetime ceiling](../custom_components/vedur_is/cap_coordinator.py)
before presenting alerts as suitable for unattended long-running use: once the
set exceeds 4,096 references, all successful polls reject until HA restarts.
This is a code finding, not an observed outage. Retire older entries based on a
documented time window instead of accumulating them forever. Keep the distinction
between a failed alert check and a successful zero count.

[NWS's weather entity](https://github.com/home-assistant/core/blob/dev/homeassistant/components/nws/weather.py)
shows that one weather entity with separate observation and forecast coordinators
is ordinary HA design. [HA's fetching guide](https://contributors.home-assistant.io/core/integrations/fetching-data/)
provides a standard coordinator for shared polling; lean on it when touching
polling again, but do not rewrite working code just to switch frameworks.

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

**Fresh install:** Remove the previous Vedur entry before setting up the rewrite.
The rewrite does not convert or delete legacy entries. To roll back, restore
the previous release and its matching backup. The [offline drill](#9e-tagged-rollback-drill)
verified that boundary without touching production.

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

Distribution is still pending. Production changes and release require explicit
approval.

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
summary under ignored `data/browser-acceptance/`. Packaging is the remaining
release gate; the rewrite has no automatic migration.
