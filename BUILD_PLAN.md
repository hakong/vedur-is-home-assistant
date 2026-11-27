# Accuracy-first rebuild: milestone roadmap

Current progress: [milestone tracker](MILESTONES.md).

November 22: [website cutover review](research/WEBSITE_LAUNCH.md) switches
website requests to `www.vedur.is`; observation, XML and CAP hosts are unchanged.
A fresh four-week archive adds later samples of completed detail hours.

November 24: [core readiness](research/CORE_READINESS.md) and the [six-hour
isolated live audit](research/RELEASE_READINESS.md#9d-sustained-isolated-pilot)
are complete for the bounded scope. [Browser setup and reconfiguration](research/RELEASE_READINESS.md#9f-setup-and-reconfiguration)
also pass. The rewrite will use a fresh install; packaging remains open.

November 27: [measured precipitation](research/RAIN_COMPARISON.md#november-27-station-admission)
is required for the first release where the evidence supports it. Three stations
now have a separate completed-hour sensor. Expand coverage station by station;
do not treat absent data or unverified zero-only series as dry readings.

Current direction (November 17): defer further UI work and return to milestones
2-7. First broaden observation evidence/admission, then examine the full forecast
horizon without inventing resolution, then revisit observed rain only where new
evidence closes its known gaps. Optional fields/statistics follow a core-readiness
review. [Full-campaign observation replay](research/OBSERVATION_COVERAGE.md) now
covers 36 stations; this is not automatic admission or a broader expiry policy.
The [bounded admission expansion](research/STATION_ADMISSION.md) adds four verified
stations for eight total; slower stations remain deferred. The [full forecast
replay](research/FORECAST_HORIZON.md) validates all 40 collected locations and fixes
hourly-content expiry masking by later-model updates. The [final observed-rain
review](research/OBSERVED_PRECIPITATION_FINAL.md) retains its deferral: receipt-time
matches do not close interval completeness/finalisation gaps. Optional
fields/statistics, more UI and automatic national admission remain deferred.

## Purpose and boundaries

Rebuild `vedur_is` incrementally, prioritising accurate presentation over feature
count. The user should understand what a value represents, where it comes from,
its unit, its measurement or forecast period, and its age. Faithful reporting does
not guarantee that an upstream instrument or forecast is correct.

Firm requirements:

- Missing, invalid, stale and zero must not be conflated.
- Observations, forecasts and derived values must not masquerade as one another.
- Fetch success must not make an old measurement appear fresh.
- Source/station substitutions and transformations must not be hidden.
- Existing production stays untouched unless deployment is explicitly approved.
- The project remains clearly unofficial; private data and credentials stay out
  of published diagnostics, fixtures and Git history.

Source selection, entity design, fallback, freshness limits and implementation
architecture are **open decisions**, not conclusions embedded in this roadmap.
Fewer APIs and less field-level mixing are promising hypotheses to evaluate, not
instructions to disregard contrary evidence.

## User direction and delegated decisions

November 24: treat the rewrite as uninstall and reinstall. Do not implement a
migration tool or endanger the existing installation. Prioritise verified
observations and forecasts over preserving old entity mappings. Forecast gusts
are out of scope; measured gusts remain supported.

Confirmed November 13, 2026:

- Retain the last valid measurement briefly when new data is missing or a fetch
  fails, keeping its original time and age visible; then mark it unavailable.
  Repeated fetches must not renew its lifetime.
- For Home, people and destinations, automatically select a reasonably nearby
  observation station within conservative limits. Show the station and allow an
  override. Keep forecasts clearly separate from measurements.
- Prefer trustworthy meaning over a complete display. Missing values and deferred
  features are acceptable; build and validate small increments.

The agent may choose sources, units, expiry limits, retention details, polling,
caching and implementation based on evidence, documenting and testing the choices.
Routine technical decisions do not require individual user approval. Ask when a
choice materially changes the intended user experience, removes an important
capability, or conflicts with these preferences. Production deployment, pushing,
merging and releases still require explicit authorization. Earlier research
reports' requests for source/presentation approval are superseded by this mandate;
their evidence and limitations still apply.

## How to use this roadmap

This roadmap and the previous API analysis report were written by a less capable
model than the intended implementing agent. Treat both as fallible starting
points, not authority. You are free to rethink, correct or replace their analysis,
recommendations and structure if they are inadequate. Verify important conclusions
against raw evidence and independent references; explain significant departures
while preserving the user's accuracy goals and production safeguards.

Work through one bounded milestone at a time. At its start, propose a small work
package and suitable validation; at its end, report evidence, conclusions,
remaining uncertainty and a recommendation. Split large milestones into focused
changes rather than implementing an entire chapter in one pass.

The questions below guide investigation; they are neither exhaustive nor a demand
to build every feature. The implementing agent should challenge assumptions,
investigate additional risks, and propose changes to the sequence when justified.
Reuse existing evidence instead of repeating research. Keep supporting detail in
reports and tests, not in an ever-growing plan.

A milestone is complete when its question has a defensible answer or an explicit
deferral with consequences and a way to revisit it. More elapsed time or more
data alone is not completion. A correct smaller release is an acceptable outcome.

## 1. Assess the research evidence

**Outcome:** a trustworthy account of what we know and what still matters.

Initial work package completed November 12: [evidence re-review](research/REVIEW.md),
raw-response integrity checks and captured-case regression tests. The review
records remaining gaps and the next bounded source/temperature-contract task.

Questions include whether the captures represent different operators, station
types, weather and reporting patterns; whether the analysis handles repeated
responses, revisions and collection gaps correctly; and which conclusions depend
on assumptions. Known concerns include early no-data backoff and sampling completed
precipitation hours before their final readings were published.

Review historical [GitHub issues](https://github.com/hakong/vedur-is-home-assistant/issues?q=is%3Aissue)
and recorded production failures. For each relevant case, demonstrate how the
proposed design prevents recurrence, add a regression test, or explain why it no
longer applies. Carry these cases forward into implementation and release checks;
tests should challenge assumptions, not merely reproduce the implementation's logic.

**Evidence and completion:** reproduce the important findings from a consistent
snapshot, identify coverage limits and run targeted checks where worthwhile.
Produce a concise findings/gaps report distinguishing documented facts,
observations and inferences. Decide which gaps block a useful first increment.

## 2. Classify APIs, stations and data meaning

**Outcome:** a usable catalogue of products and their contracts.

Bounded work package completed November 13: [product catalogue and temperature
contract](research/PRODUCTS.md), with a reproducible 40-location temperature
inventory. Product families have explicit dispositions; temperature is the only
deepened field contract. Timezone/interval alignment remain open before coding;
forecast, precipitation and other field contracts are explicitly deferred.

Investigate endpoint purposes, station identities/aliases, physical versus virtual
locations, operators, capabilities and differing coverage. Explore field types,
units, sentinels, quality flags, coded values, response errors, history boundaries
and batch/individual differences. For time, examine timezone, averaging or
accumulation periods, publication delay, revisions, backfill, preliminary records,
forecast issue/valid times and caches.

**Evidence and completion:** catalogue documented endpoints and known website API
families, with a disposition for each: investigate, candidate, defer or out of
scope. Deep validation concentrates on candidate products. Provide reproducible
examples and station/field profiles, clearly separating absent evidence from
permanent lack of support. Do not claim undocumented API discovery is exhaustive.

## 3. Compare source strategies, including dynamic locations

**Outcome:** an evidence-based recommendation on whether mixing can be avoided.

Bounded study completed November 13: [source strategy and location feasibility](research/SOURCE_STRATEGY.md),
with reproducible age-sensitivity and eight-public-location comparisons. The
recommendation is separate product sources without field filling, beginning with
official ten-minute temperature. Source selection can now proceed under the
delegated decisions above. The report records UTC evidence and unresolved interval
boundaries; the recommendation remains subject to further evidence.

Compare official JSON, Gottvedur and XML approaches, including single-source
designs and separate sources for separate products. Distinguish using one API for
observations and another for forecasts from merging their fields into one apparent
observation. Consider semantics, coverage, freshness, reliability, documentation,
usage terms and maintenance risk, not just how many fields can be filled.

Home, person-following and selected tracker weather remain intended use cases.
Explore representative locations/routes early: available products, station
distances, terrain/elevation limitations, missing values and selection changes.
Coverage is not proof that a station represents the weather at a person's location.

**Evidence and completion:** compare equivalent records where possible, explain
disagreements, and show what each design loses without fallback. Recommend source
boundaries and the smallest useful increment, with alternatives and limitations.
Document the decision against the user direction above; seek review for material
departures rather than every technical choice.

## 4. Design the Home Assistant presentation

**Outcome:** a clear proposal for what users will see and what it means.

Bounded design completed November 13: [HA temperature presentation](research/HA_PRESENTATION.md).
Select official ten-minute temperature for a fixed-1474 pilot, with explicit
current/retained/missing/stale/error states, a 30-minute measurement-age ceiling,
independent expiry and a bounded retry policy. Offline policy tests and archived
poll replay validate the design. The limit is not a universal station policy.
Milestone 5 implements this slice, with a documented two-minute skew tolerance.

Explore observation sensors versus forecast/weather entities, including how to
represent a current condition when no observed condition exists. Consider station
and provider metadata, age/period visibility, optional entities and understandable
availability reasons. Decide how faithful upstream reporting interacts with quality
concerns such as humidity above 100%, invalid timestamps or unknown condition codes.

For each proposed field, document its source meaning, time period, native unit,
HA property/device class, display conversion, precision and statistics behaviour.
Desired local conventions include Celsius, m/s and hPa, while respecting HA user
overrides. Amount in mm, rate in mm/h and probability in percent are distinct;
pressure reference levels, gust periods and coded visibility/cloud cover also
need explicit interpretation.

**Evidence and completion:** provide representative healthy, missing and stale HA
states, a compact field table, and justified freshness/polling/cache/error policies.
Check HA documentation and behaviour rather than assuming its entity model fits.
Document the presentation and first increment before feature coding. Proceed
within the delegated direction; surface material user-facing tradeoffs for review.

## 5. Build and demonstrate a small end-to-end increment

**Outcome:** the smallest useful feature within the agreed direction works correctly in HA.

Bounded demonstration completed November 13: [temperature pilot](research/TEMPERATURE_PILOT.md).
Three real HA sensors, isolated Podman HA 2026.11.0, archived parser/model replay,
raw-HTTP-to-HA fault tests, lifecycle/expiry checks and a live browser demonstration.
Only 1474 is admitted; no production deployment. The report records remaining
limits and distinguishes actual captures from synthetic test cases.

A fixed-station temperature sensor is one possible starting point, not a required
architecture. Choose a narrow slice that tests the important design assumptions.
Consider parser/data-model boundaries, asynchronous fetching, provenance, expiry,
request sharing and recovery without building abstractions for hypothetical needs.

**Evidence and completion:** use captured fixtures and controlled failures, then
demonstrate raw response -> interpreted value -> HA state in isolated Podman HA.
Test update, expiry, reload and restart, including whether restored values imply
false freshness. Review the demonstration before expanding scope.

## 6. Expand validated basic data

**Outcome:** a useful, bounded observation feature set across representative stations.

Work package 6A completed November 13: [humidity/dew-point evidence and contract](research/MOISTURE_CONTRACT.md),
36-station archived inventory and a regression fix for expiry surviving null
revisions and clock corrections. This study preceded the implementation below.

November 14: [work package 6B](research/MOISTURE_PILOT.md) implements that contract
with independent field state and a shared request. No new stations or sources.

November 14: [work package 6C](research/WIND_CONTRACT.md) establishes wind periods
and documents zero-direction/Calm conflicts using captured responses.
[6D](research/WIND_PILOT.md) implements speeds and guarded bearings at 1474,
with raw-to-HA regression tests and live isolated validation.

[6E](research/PRESSURE_CONTRACT.md) validates and implements sea-level and
station-level pressure separately, without inferred averaging periods or reduction.

[6F completes the bounded milestone](research/BASIC_OBSERVATIONS.md): eight fields
at four reviewed stations across three providers, original-row HTTP-to-HA tests,
full archived model replay and isolated live checks. Slower/unreviewed stations,
visibility/cloud cover and long-term statistics are explicitly deferred with
revisit criteria, not implicitly supported.

Assess temperature, humidity, dew point, wind, gust, direction and pressure in
manageable groups; add only fields whose contracts are understood. Investigate
partial records, sparse stations, source failures, suspect values and changing
capabilities. Visibility, cloud cover and manual-station support may warrant
separate decisions. Explore clear configuration, entity defaults, stable identities
and registry behaviour without letting UI convenience hide data limitations.

**Evidence and completion:** each admitted field has raw-to-HA comparisons and
regressions for relevant edge cases. Missing one field does not needlessly erase
others, and polling/cache behaviour is measured. This increment may proceed to
pilot/release without waiting for every later feature.

## 7. Evaluate forecasts and precipitation separately

**Outcome:** defensible support or explicit deferral for each proposed capability.

November 14: [7A forecast evidence/contract study](research/FORECAST_CONTRACT.md)
completed across 40 locations and 40,320 chart polls. Chart forecasts have no run
timestamp, overlapping arrays, variable spacing, model-specific missing fields
and sentinel bearings. Recommend a separate Gottvedur point product, with
precipitation/daily summaries deferred. Newly found provider page summaries need
their own audit; no forecast runtime added yet. Next bounded task: 7B parser/cache
with captured and synthetic regressions before HA forecast presentation.

November 15: [7B parser/cache complete](research/FORECAST_PARSER.md), including
4,032 complete archived-response replays and independent check/content expiry.
No forecast entities deployed. Follow-up: 7C precipitation semantics; transport,
scheduled expiry and forecast-only HA presentation still need acceptance.

November 15: [7C1 forecast precipitation](research/FORECAST_PRECIPITATION.md)
validates amounts against archived chart responses and provider page sums. Only
adjacent whole-hour IG intervals are admitted by the parser; first/gapped/model
transition periods stay unknown. No rates, daily totals or HA exposure added.

November 15: [7C2 observed rain decision](research/OBSERVED_PRECIPITATION.md)
separates receipt-time completeness from retrospective joins; observed rain is
explicitly deferred with reopening criteria. [7D completes milestone 7's bounded
scope](research/FORECAST_PILOT.md): separate hourly-only HA forecasts, bounded
transport/backoff, independent expiry/subscriber updates, diagnostic status and
HTTP-to-HA acceptance. No measured-looking forecast current state, daily totals,
probability or source filling. Persistent pilot/production remain untouched.

For forecasts, examine location/model/run identity, valid times, changing step
sizes, overlapping products, conditions and revisions. Explore HA forecast support
without manufacturing resolution or implying that forecast conditions were
measured. Provider-code mapping, solar day/night handling and any daily summaries
need their own evidence and clear labelling.

For precipitation, investigate amount versus rate versus gauge counter, interval
boundaries, completeness, resets/corrections and delayed publication. Revisit
ten-minute versus preceding-hour comparisons across wet/dry cases and operators.
Forecast intervals and precipitation probability require independent validation.
Assess what, if anything, can safely be aggregated or converted.

**Evidence and completion:** recommend and validate one capability at a time using
worked examples and regression tests. Account for missing/overlapping intervals,
variable forecast spacing and revisions. Unknown values remain unknown. Unresolved
precipitation must not prevent otherwise trustworthy forecasts or observations.

## 8. Develop optional locations and alerts

**Outcome:** useful additions that preserve the validated data semantics.

November 15: [8A location policy](research/LOCATION_POLICY.md) implements and tests
coordinate resolution, separate product selection, conservative distances,
explicit overrides and rejection of superseded-location results. This is a pure
policy boundary, not HA location entities. Next: 8B runtime sharing, source
subscriptions and raw-to-HA movement/expiry acceptance.

November 15: [8B1 shared runtime](research/LOCATION_POLICY.md#8b1-shared-station-runtime)
connects fixed entries to reference-counted station/product coordinators, with
cancellation, reload, expiry and request-sharing tests. Next bounded task: 8B2
Home/person/tracker source adapters and entities; do not treat shared-runtime tests
as evidence that movement and real source subscriptions already work.

November 15: [8B2 location entities](research/LOCATION_POLICY.md#8b2-location-entities)
connects selected Home/person/tracker sources to measured sensors and separate
hourly forecasts, with explicit overrides and selection diagnostics. Real HA
tests cover movement, bounded fallback, invalid coordinates, sharing, expiry and
restart. Coverage remains the reviewed station set.

November 16: [8C acceptance review](research/LOCATION_POLICY.md#8c-bounded-acceptance-review)
fixes cancellation-safe cleanup and diagnostics when no candidate is usable, with
movement/setup/unload regressions. This completes the bounded backend scope.
Next: milestone-9 browser and sustained pilot validation; broader stations and
geographic alerts remain deferred. No deployment authorization is implied.

For Home, people and selected trackers, revisit the earlier feasibility study.
Explore selection/fallback policies, distance and terrain limitations, missing
coordinates, zone handling, movement, request races and shared locations. Consider
how stable entities can make selected sources clear and avoid displaying weather
from a previous location.

For CAP alerts, investigate message identity, updates/references, cancellations,
expiry, geography, language and severity. Distinguish an empty successful check
from failure to check. Standardisation helps but does not validate every lifecycle.

November 14: [CAP pilot](research/CAP_PILOT.md) brought forward at the user's request.
Countrywide active/upcoming counts use the official index and full CAP messages;
captured and synthetic HTTP-to-HA tests cover lifecycle and failure handling.
Location filtering and notifications remain deferred. This is independent of
milestone 6's basic-observation work.

**Evidence and completion:** treat locations and alerts as independent work
packages with their own recommendations and tests. Replay movement and alert
lifecycles, identify synthetic-only coverage, and demonstrate understandable HA
states. Neither feature requires a map/custom frontend or blocks a smaller release.

## 9. Validate, pilot and release a bounded scope

**Outcome:** evidence that the advertised scope is ready, not a claim of perfection.

November 16: [9A release-readiness audit](research/RELEASE_READINESS.md) records the
remaining gates, corrects location quality diagnostics and validates per-entity
units through sharing/movement/reload. Next: disposable browser acceptance; no
production migration, release or persistent-pilot changes are implied.

November 16: [9B stock-card browser checks](research/RELEASE_READINESS.md#9b-stock-card-browser-acceptance)
exercise controlled observations/forecasts, rejection, expiry, recovery, reload,
cold loads and mobile-width reconnects. HA hides forecast lists of <=2 points;
forecast-only cards work with longer lists, while the dialog retains an Unknown
current header. No invented current values or forecast padding. Setup/reconfigure
UI and expanded diagnostic inspection remain the next bounded acceptance task.

Investigate failure/recovery, rate limits, caching, schema drift, unit overrides,
statistics, configuration changes, restart/reload and supported HA versions.
Consider real-browser/mobile testing where frontend behaviour is involved, and
isolate optional frontend failures from core data. Review attribution, licensing,
privacy, migration of existing entity identities/meanings and rollback.

**Evidence and completion:** agree pilot scope, duration and acceptance criteria
before monitoring. Compare raw inputs with HA values, periods, locations, units and
age across representative stations. Use controlled tests for rare failures; elapsed
time cannot replace missing wet-weather or lifecycle evidence. Resolve correctness
defects or remove affected features from scope. Review results and migration with
the user before any production deployment or HACS release.

## Starting evidence and references

- [Collection plan and limitations](research/README.md).
- Local first review: `../vedur-api-research/analysis/2026-11-08/REPORT.md`, with
  snapshot, endpoint/field profiles and response references. It is evidence to
  reassess, not an authoritative design. Bulk captures/databases stay local;
  publish only necessary redacted fixtures and reviewed findings.
- [Official weather schema](https://api.vedur.is/weather/openapi.json), provider
  parameter definitions and CAP documentation; preserve versions used as evidence.
- HA [sensor](https://contributors.home-assistant.io/core/entities/sensor/) and
  [weather](https://contributors.home-assistant.io/core/entities/weather/) contracts,
  checked against the versions actually supported and tested.

Observed conditions use a separate SYNOP sensor with its original report time.
Eight AWS stations, three SYNOP stations and four forecast locations are supported.
Slower-station retention remains deferred; never learn longer expiry from
outages. Further UI development remains deferred. Investigate provider daily
summaries before deriving ours.
Production deployment and release remain explicit approval points.
