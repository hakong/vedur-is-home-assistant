# Initial evidence re-review, November 12, 2026

The earlier report's main caution is supported: matching station IDs, field names
and timestamps do not establish equivalent measurements. The archive is useful
enough to proceed with source and presentation decisions for a small temperature
increment. It does not justify rebuilding every previous feature yet.

This completes the initial evidence-audit work package in milestone 1. Detailed
product contracts, source selection and HA presentation remain to be decided.
Production and the running collector were not modified.

## Evidence checked

A consistent SQLite backup ends at **2026-11-12 10:47:55 UTC**, with **191,765
requests** across the existing 40-location campaign. SQLite's structural check
passed. All **66,416** stored response bodies passed SHA-256 and size verification.
These checks establish archive integrity, not meteorological correctness.

The previous profiler was rerun against this snapshot: 584 station/product
profiles, 13,183 field profiles and no unhandled analysis errors. A separate
[chronological audit](audit.py) reads the raw responses to check temperature
availability and timing without relying on the profiler's grouped records.
Every poll remains an event, including repeated bodies and revisions.

Local results are under `vedur-api-research/analysis/2026-11-12-review/` in the
workspace: `snapshot.sqlite3`, `audit.json`, and `profiles/`. The original
November 8 analysis remains intact. [Captured excerpts](../tests/fixtures/review_cases.json)
carry request IDs, request/receipt times, URLs and original body hashes.

## Findings that affect the rebuild

**Fields can arrive after the record.** Akureyri police station (3470), requests
1202 and 1242: the same `2026-11-02T00:30:00` record first has `t: null` and
`f: 5.92`, then `t: 10.1` with unchanged wind. The chronological audit found 103
null-to-temperature transitions at unchanged timestamps for this station.
Ignoring unchanged timestamps would miss those temperatures. A newer timestamp
alone also cannot establish that every field has a usable new measurement.

**Typical arrival delay does not describe what users usually see.** These are
poll-sampled medians, in minutes, across the snapshot:

| Station/product | First seen with temperature: age | Temperature age across successful numeric polls |
| --- | ---: | ---: |
| Urridaholt 1474, official ten-minute | 3.46 | 8.45 |
| Urridaholt 1474, Gottvedur latest | 13.80 | 13.81 |
| Urridaholt 1474, XML observations | 8.64 | 34.41 |
| Kauptun 31475, official ten-minute | 8.46 | 13.45 |
| Hornbjargsviti 2862, official ten-minute | 8.46 | 23.45 |
| Sandbudir 6975, official ten-minute | 8.46 | 34.01 |

The first column excludes values already present at the first poll. The second
counts repeats and includes initially old values. Neither is a time-weighted
availability percentage or an exact publication schedule. Missing rows, failed
requests and invalid XML records are counted separately. Naive dates are still
provisionally interpreted as UTC. We must verify that contract before HA coding.

**A long gap is not proof of a slow reporting schedule.** Gjogur 2693 and
Markalaekur 26400 returned very old data, then resumed shorter intervals. Gjogur's
official product also omitted the station entirely in many successful responses.
Automatically learning a relaxed expiry from these gaps could normalise an outage.
The slower regular 30-minute and 60-minute sequences need to be distinguished
from such interruptions before choosing freshness policies.

**Ten-minute and hourly products are not interchangeable.** The captured hourly
Urridaholt record labelled 21:00 was already returned at 20:18, then revised as
`count_measurements` rose from 1 to 3. Temperature changed from 5.0 to 4.8.
At another shared timestamp, ten-minute gust was 0.8 m/s, while hourly and
Gottvedur gust were 1.4 m/s. The official parameter descriptions explicitly give
different gust periods. These examples reproduce the earlier report's findings.

**Invalid records and coded fields still need explicit handling.** Confirmed
examples include XML `valid="0"` with a current-looking timestamp, raw data
dated 2140, visibility code 65 meaning 15 km, cloud amount 8 meaning overcast
in oktas, and an ISO midnight paired with the preceding date's `hour: 24`.
An HTTP 200 can contain a provider 404 or 500 error. Tests retain each distinction.

**Precipitation is still unresolved.** Corrected `r` remained null throughout the
sampled official latest products. The regenerated profile finds 160 complete
six-reading windows at three stations whose sums match Gottvedur latest amounts.
That is supporting evidence, not a general contract: the detail-sampling blind
spot remains, and the retrospective join can combine revisions captured at
different times. It does not prove what was available together in real time.
The same-station, same-time Gottvedur individual-null versus batch-zero example
is also reproduced. No rain conversion is admitted by this review.

**Forecast and alert coverage has expanded.** The broader profiler now sees
Gottvedur chart precipitation at 35 selected locations. Changing forecast steps
and their accumulation periods remain unresolved; presence alone does not settle
units or interval boundaries. CAP first became nonempty in the active-index
captures on November 10 at 16:34 UTC, request 159411. There are now 45 complete
JSON messages: 21 Alert and 24 Update, all Actual. There is still no captured
Cancel, Test or Exercise lifecycle. Alert interpretation is a later work package.

**Catalogue membership changed during the campaign.** Gottvedur's saved map
responses went from 122 to 248 observation features and 220 to 420 forecast
features (requests 155168/155170 versus 159762/159764). This does not prove that
new instruments appeared or that every listed product works. It reinforces that
map membership and permanent station capability cannot be treated as equivalent.

## What is tested, and what remains open

[Evidence tests](../tests/test_audit.py) exercise 19 captured excerpts plus
synthetic faults. They establish research facts and audit behaviour; they are
not yet acceptance tests for a new HA sensor. In particular, observing a problem
in a fixture does not mean the future integration already prevents it.

| Existing issue/failure | Evidence or requirement carried forward |
| --- | --- |
| [#4: precipitation meaning](https://github.com/hakong/vedur-is-home-assistant/issues/4) | Tests preserve null versus zero, counters versus amounts, and product-specific periods. Rain entities wait for a justified interval contract. |
| [#5: sunny at night](https://github.com/hakong/vedur-is-home-assistant/issues/5) | No condition inference in the first temperature increment. Later tests must validate provider codes and location/time-aware solar fallback, if chosen. |
| [#9: pressure class](https://github.com/hakong/vedur-is-home-assistant/issues/9) | Resolve HA atmospheric-pressure semantics and sea-level versus station pressure before adding that field. |
| [#2: deprecated registry API and wrong repository URL](https://github.com/hakong/vedur-is-home-assistant/issues/2) | Add HA compatibility and manifest checks when building entities; research-only tests cannot close these. |
| [#6: branding](https://github.com/hakong/vedur-is-home-assistant/issues/6) | Release consideration, not a measurement defect. Retain the unofficial disclaimer and verify asset rights. |
| Old values, mismatched station sensors, hidden source substitutions | Preserve source/product/station and measurement time; test every exposed value against its source. No silent field or station filling in an initial experiment. |

Missing evidence includes conditional GET behaviour, rare failure recovery,
seasonal cadence, exact timestamp contracts, precipitation interval semantics
and complete CAP lifecycles. The initial no-data backoff and early historical-hour
queries still limit this campaign. More identical polling cannot close all of
these questions. Tests can supply controlled faults, but must be labelled synthetic.

## Next bounded work package

Latest handoff, November 14: [milestone 6 is complete for a bounded pilot](BASIC_OBSERVATIONS.md).
Temperature, humidity, dew point, wind speed/gust/guarded bearing and two pressure
reference levels run at 1474, 31475, 3470 and 3229. Captured rows now pass through
HTTP into HA without station remapping; all 3,022 archived polls also replay
through the actual model for these stations. Eight fields have independent age
and provenance, no cross-source or cross-station filling. Pressure uses HA's
atmospheric-pressure class; ambiguous bearings are unknown with diagnostics.
The isolated HA pilot runs all four stations alongside CAP. Production and
collector untouched; local commits only. 205 tests pass in pinned HA 2026.11.0,
external network disabled. Existing framework/research resource warnings remain.

Subsequent handoff November 14: [7A forecast study complete](FORECAST_CONTRACT.md).
Rechecked all 40,320 individual chart polls for 40 locations. No chart run time,
no probability field; overlapping arrays, 1/3/6-hour points, null later-model
humidity, -99 bearings and same-model/time revisions are captured and tested.
Recommend Gottvedur as a separate forecast product, without XML/observation
field filling. Public page inspection found a separate daily-summary structure,
not a validated daily API; do not assume full-day boundaries from its names.
Runtime, pilot and production remain unchanged. No collector expansion.
221 tests passed in offline pinned HA 2026.11.0; changed Python passes Ruff.

Latest handoff November 15: [7B forecast parser/cache complete](FORECAST_PARSER.md).
4,032 full archived replies replay through the new code, without field filling.
A trial two-hour content ceiling caused artificial gaps: substantive changes can
be 3.25 hours apart. Adopt four hours without meaningful future-point changes and
one hour without a successful check, independently. Same/trimmed replies cannot
renew content age. Missing run time remains unknown; this cannot prove model age.
No HA forecast entity/client/timers yet, and no production/pilot/collector changes.
253 tests pass in offline pinned HA 2026.11.0, including 32 new regressions;
changed Python files pass Ruff. Existing resource/framework warnings remain.

Latest handoff November 15: [7C1 forecast precipitation complete](FORECAST_PRECIPITATION.md).
All 40,320 chart polls classified; two saved provider pages corroborate interval
amounts through unweighted daily sums. Those pages extend one midnight point
beyond each chart and may have only a partial first day. Admit only adjacent
whole-hour IG amounts, with explicit start/end; unknown periods/values stay
unknown. No rates, totals, probability, model-gap expansion or HA rain entity.
Rain revisions now affect the cache; predecessor trimming/restoration does not
falsely renew its lease. All 4,032 archived forecast polls replay successfully with
rain lineage/interval assertions and unchanged availability. 270 tests pass,
changed Python passes Ruff; existing framework/resource warnings remain.
Production, pilot and collector are unchanged; local commits only.

Latest handoff November 15: [7C2 observed rain](OBSERVED_PRECIPITATION.md) explicitly
deferred after receipt-order analysis: 133 complete matching poll comparisons at
receipt, versus 341 retrospectively (208 complete only later). Official corrected
amounts still absent in the sample; counters do not substitute for amounts.
[7D completes the bounded milestone](FORECAST_PILOT.md): hourly-only weather
entities plus independent status diagnostics, chart HTTP/backoff, subscription
updates and expiry without polling. Current condition/temperature remain unknown,
not forecasts disguised as measurements. 291 tests pass, including real HTTP to
HA actions; no persistent pilot, production, collector or GitHub changes.

Subsequent handoff: [8A location policy](LOCATION_POLICY.md) implemented with 14
tests. Standard coordinates/person-zone fallback, independent reviewed products,
10/25 km limits, at most 2 km extra fallback, explicit overrides, sharing keys and
generation checks for superseded-location results. This is not yet runtime HA
location support. No private location data, new requests or deployment added.
Final full suite: 305 tests pass in offline HA 2026.11.0; changed Python passes
Ruff. Existing HA/research resource warnings remain.

Subsequent handoff November 15: [8B1 shared station runtime](LOCATION_POLICY.md#8b1-shared-station-runtime)
is wired to fixed observation/forecast entries. Multiple consumers share one
request/cache; unloading one cannot stop another. Final release drops data but
retains backoff, and joining/reloading cannot renew measurement/content age.
Cancellation, teardown races, setup/unload failures and actual HA entry reloads
are tested. No location entities/subscriptions, new stations or deployment added.
322 tests pass in offline HA 2026.11.0; changed Python passes Ruff. Existing
framework/research resource warnings remain. Local commit only.

Subsequent handoff November 15: [8B2 location entities](LOCATION_POLICY.md#8b2-location-entities)
implemented for explicitly selected Home/person/tracker sources. Eight measured
sensors, separate hourly-only weather and two selection diagnostics per entry;
setup/reconfigure overrides preserve identity. Only reviewed nearby candidates
are polled, including bounded backups for automatic recovery; all requests shared.
Movement invalidates old-place data before waiting, and subscriptions re-evaluate
availability on expiry. HTTP-to-HA tests include real captured station values,
synthetic movement/failure, missing coordinates/zones, sharing, expiry and restart.
No browser/persistent pilot/production deployment, collector changes or GitHub push.
346 tests pass in offline HA 2026.11.0; Ruff and changed-file formatting checks
pass. Existing framework/research resource warnings remain. Local progress commit.

Latest handoff November 16: [8C acceptance review](LOCATION_POLICY.md#8c-bounded-acceptance-review)
reproduced and fixed interrupted location cleanup and lost diagnostics when all
candidates expire. Six new tests cover these failures, rapid return during shared
ownership/closing, setup failure and refused unload. Milestone 8 is complete for
the reviewed location backend and countrywide CAP scope, not release readiness.
Production, persistent pilot, collector and GitHub remain unchanged.
Full suite: **352 tests pass** in offline HA 2026.11.0; changed Python passes Ruff
and formatting checks. Existing HA/research resource warnings remain.

Latest handoff November 16: [9A release-readiness audit](RELEASE_READINESS.md)
fixes missing location quality evidence (rejected raw value/time, flags and wind
context) using the fixed-station helper. Four new HA tests cover rejection,
recovery and independent unit preferences through shared products/movement/reload.
README now accurately describes forecast/location support and the production
upgrade prohibition. No persistent pilot, production, collector or GitHub changes.
356 tests pass in offline HA 2026.11.0; changed Python passes Ruff and formatting
checks. Existing HA/research resource warnings remain.

Latest handoff November 16: [9B stock-card browser acceptance](RELEASE_READINESS.md#9b-stock-card-browser-acceptance)
adds a disposable HA fixture and system-Chromium harness. Captured numerical
values have explicitly synthetic timestamps/extra forecast rows; no live API,
private coordinates or production credentials are used. Desktop and mobile-width
checks cover stock cards/dialog, action/subscription equality, rejected readings,
expiry, invalid location, recovery, reload, cold loads and reconnects. HA suppresses
lists of <=2 forecast points; longer forecasts render despite unknown current
condition. Keep those semantics truthful, and recommend `show_current: false`.
The full backend suite still passes **356 tests**; browser checks are separate
from that count. No runtime product code, persistent pilot, production, collector
or GitHub changes. Browser setup/reconfigure and expanded diagnostic inspection
remain; mobile emulation does not establish companion-app compatibility.

Latest handoff November 17: [broader observation evidence](OBSERVATION_COVERAGE.md)
returns to core milestones 2/6; further UI work is deferred at the user's request.
The collector completed its 14-day campaign normally November 15. A consistent
final snapshot has 256,268 requests; this work replays all 4,032 official ten-minute
batch polls, 36 stations/eight fields, through actual parsing and field state.
All 1,161,216 field/poll checks preserve visible-value provenance and freshness.
The final days add real same-time wind withdrawals and a numeric bearing revision;
new HTTP-to-HA tests confirm the existing model handles them without hiding other
fields or renewing expiry. No runtime policy/admission changes were needed.
The report separates regular 30/60-minute stations from interrupted ten-minute
stations; a median alone must not set expiry. The quirk register now links each
group to implemented protections, tests or explicit exclusions. Captured versus
synthetic coverage is distinguished; no exhaustive all-endpoint claim.
Verification: **364 tests pass** in offline HA 2026.11.0; changed Python passes
Ruff and formatting checks. Existing framework/research resource warnings remain.
No live requests, runtime admission/policy changes, collector changes, production
deployment or GitHub push. Local progress commit only.

Subsequent handoff November 17: [station admission expansion](STATION_ADMISSION.md)
adds observations at 1470, 3471, 4380 and 5960 after ten bounded live requests
establish individual-basic/batch-all parity for every used field and metadata
agreement with the campaign catalogue. Exact public responses and hashes are
retained. Fixed-station HTTP-to-HA tests preserve source values/times/IDs and owner
metadata, including temperature-only 4380. Location regressions cover the new
Akureyri backup, shared ownership, recovery, no humidity borrowing, movement and
out-of-range products. Forecast admission remains its original five stations;
its dictionary no longer inherits new observation admissions automatically.
The older four-station replay now freezes its historical scope rather than
following the runtime allowlist. Thirty/sixty-minute stations remain explicitly
deferred; no expiry relaxation or added sources. Only setup wording was corrected
to avoid the obsolete station count; UI development remains deferred.
Verification: **373 tests pass** in offline HA 2026.11.0, plus successful changed
Python lint/format and translation JSON checks. Existing framework/research
resource warnings remain. Ten live read-only probe requests; no persistent pilot,
collector changes, production deployment or GitHub push. Local progress commit.

Latest handoff November 17: [full-campaign forecast validation](FORECAST_HORIZON.md)
replays all 53,760 chart polls at 40 locations through the actual parser/cache.
The 1/3/6-hour boundaries, missing ECM humidity and 19 icons remain consistent;
6975 has a real shortened hourly horizon, preserved in a complete response fixture.
Synthetic regression exposed and fixed ECM-only updates renewing unchanged hourly
content. Only the publishable hourly sequence now renews that lease; the full
baseline prevents known later points looking new. Replay after the fix introduces
no availability gaps: 45,979 available, 7,777 missing and four retained. Complete
captured revisions pass HTTP-to-HA tests; missing rain mutations remain labelled
synthetic. **383 tests pass**, changed Python passes Ruff/format checks; existing
framework/research warnings remain. No new source, station admission, UI, live API
requests, production/persistent pilot changes or GitHub push. Local commit only.

Latest handoff November 17: [final observed-rain review](OBSERVED_PRECIPITATION_FINAL.md)
replays 53,384 relevant requests. Corrected official rain remains null. Receipt-time
six-reading sums match latest in 335 polls, but only 198 distinct station/end times
(80 wet); retrospective joining adds 681 matches unavailable at receipt. The
collection timing still leaves finalisation/completeness unresolved. Captured
same-time null-to-amount revisions, old numeric zero, backwards latest time and
raw counter decreases now have regression fixtures. Synthetic omission/late/null
cases exercise the research algorithm separately; omitted rows in a replacement
hour no longer survive as false completeness. No observed-rain feature is added.
**396 tests pass** in offline HA 2026.11.0; no live requests, production, collector,
persistent pilot or GitHub changes. Local progress commit only.

November 22: the [post-launch audit](WEBSITE_LAUNCH.md) verifies equivalent
website API responses on `www.vedur.is`, and the rewrite now requests that host.
Official observation, XML and CAP URLs remain on their original hosts. The
official weather schema now documents precise time bounds for history. A separate
28-day archive preserves post-launch responses and adds delayed observation-detail
checks; the November 1-15 archive remains the pre-launch baseline.

November 22: [core readiness](CORE_READINESS.md) traces admitted products to HA
and records the forecast lease and CAP reload regressions. Forecast replay kept
the previous availability counts across all 53,760 archived polls. CAP review
validated 88 complete captured messages against their requested identities.

November 23: the [bounded backend review](CORE_READINESS.md) is complete.
Observation expiry cannot be undone by clock rollback and reload; fixed-station
diagnostics keep the original time and expiry visible on unavailable readings.
The post-launch replay confirmed a real round of unchanged forecasts hitting
the content deadline, with genuine recovery on the next poll. The expiry policy
is unchanged; track its availability impact in the new archive and live pilot.

November 23 follow-up: the [rain comparison](RAIN_COMPARISON.md) separates
provider table values from receipt-time and later detail checks; its first short
sample does not admit observed rain. Forecast expiry is still a four-hour content
policy, with one shared post-launch incident tracked in [the replay](FORECAST_HORIZON.md#post-launch-expiry).
The [disposable smoke test and compatibility review](RELEASE_READINESS.md#9c-live-smoke-and-upgrade-boundary)
cover the live raw-to-HA path and the synthetic legacy rollback boundary.

November 23 evening: recovered the five paused official observation jobs with
[bounded retries on previously working routes](WEBSITE_LAUNCH.md). The
[six-hour isolated HA pilot](RELEASE_READINESS.md#9d-sustained-isolated-pilot)
is running. Use its raw-to-HA checker after it ends before closing the live gate.
Optional fields/statistics and UI remain deferred. Longer forecasts need truthful presentation
and content-age policy; do not label them hourly or derive daily totals by default.
Further station admissions need equivalent evidence; this is not national runtime
coverage. Production, release and sustained deployment require explicit approval.

November 23 parallel work: the [tagged rollback drill](RELEASE_READINESS.md#9e-tagged-rollback-drill)
restored legacy HA identities, dashboard references and Recorder history in a
disposable configuration. It does not make the rewrite an in-place upgrade.
The [evening rain comparison](RAIN_COMPARISON.md#evening-check) records more
matches but still insufficient evidence at receipt; no policy changed.

November 24: the [six-hour live audit](RELEASE_READINESS.md#9d-sustained-isolated-pilot)
passed for the bounded scope. The independent replay now checks all observation
fields, the full hourly field projection including omissions, and the no-alert
CAP counts. One real observation gap recovered without relabelling the retained
measurements as new; two moved locations recovered by the next sample.

November 24 setup follow-up: [real-browser acceptance](RELEASE_READINESS.md#9f-setup-and-reconfiguration)
covers clean setup and reconfiguration. Overrides apply in place, preserving
eligible readings and entity IDs. User-facing wording is production-ready;
Blönduvirkjun remains observation-only. No production changes.

November 24 core follow-up: the rewrite will be a fresh install, not a migration.
[Forecast pressure and condition review](FORECAST_HORIZON.md#pressure-gust-and-condition-follow-up)
adds hourly pressure and restores the older exact website icon mappings. The
archive shows carried-forward observation icons with newer AWS timestamps.
Next: evaluate observed conditions using the original SYNOP time. No new runtime
source, guessed gust, or production deployment.

November 24: [observed SYNOP conditions](CORE_READINESS.md#synop-observed-conditions)
are available as an opt-in fixed-station sensor. They expire from the original
report time and never substitute for a forecast or an AWS measurement.
Forecast gusts are out of scope; no deployment.

November 24 evening: [CAP follow-up](CAP_PILOT.md#november-24-25-wind-warnings)
verified the Central Highlands bulletin against live, disposable HA and now
replays actual revisions and a one-minute Update offline. No production or
alert delivery changes.

## November 27 collector check

Snapshot through November 27 08:22 UTC from the four-week post-launch archive:
101,885 requests, 37,971 compressed bodies (154 MiB), 36 physical stations
and four virtual locations. No HTTP 429, truncated bodies or recorded collector
parse errors. HTTP 200 with JSON 404 accounted for 13,167 requests, all website
observation products; 970 empty CAP replies were normal HTTP 204. The active CAP
index had 14 failed requests, mostly clustered during the November 26/27 warning
period, and recovered. The longest official ten-minute observation capture gap
was 190 minutes on November 23 after HTTP 404 (request 14009), before the
collector's route-retry correction. It is not evidence of a 190-minute station
cadence. The service was running and the December 20 22:18 UTC end was unchanged.

| Product | Replay result |
| --- | --- |
| AWS observations | [Raw-number and age checks](observation_coverage.py) passed across 1,235 polls and 355,680 field checks. At the eight admitted stations, 65,954 field samples were current, 428 were retained and 279 had expired. The rest were unavailable for missing fields, quality rejections or request failure. Urriðaholt temperature and wind were current on 1,234 of 1,235 sampled polls; the lone retained result was the known HTTP 404. |
| SYNOP conditions | 1,234 successful batches replayed for three stations. Of 3,702 station samples, 177 were current or retained; most had no applicable code or were stale. Keep observed conditions separate and optional. |
| Hourly forecasts | [Parser/cache replay](replay_forecasts.py) processed 17,000 chart polls: 14,840 available, 2,125 empty at five locations, 35 expired. The expired samples are one shared November 23 event, not 35 independent incidents; every affected location recovered when content changed. All four admitted locations had 424 of 425 polls available. Request 86078 at Urriðaholt gives 11 m/s, 6 C, 963 hPa (as supplied) and 0.3 mm for 17:00-18:00 UTC at the November 26 18:00 point. |
| Measured precipitation | Official `r` was null in all 71,557 observed ten-minute/hourly rows. From November 23 12:00 UTC, 927 of 1,492 numeric website station-hours matched complete detail already captured, with no mismatches; 565 lacked comparable detail at first receipt. Another 26 matched later detail. Missing comparison evidence does not make the website wrong or identify when to publish a number live. Keep observed rain deferred. |
| CAP | The operational parser accepted all 122 full archived JSON messages (46 Alert, 76 Update) against the requested identity. The separate [live HA run](CAP_PILOT.md#november-24-25-wind-warnings) matched all 331 state samples to the captured bulletins, including scheduled onset and expiry. It did not overlap the later CAP request failures. |

For example, Urriðaholt's November 25 17:00-18:00 UTC total was 1.1 mm in the
website table at 18:08 (request 64104) and in the latest API at 18:10 (64140).
The six ten-minute amounts confirmed it at 18:15 (64229), not at first sight.

Forecasts verified against measurements are a different check from forecast
parsing. In the November 26 Urriðaholt example, the chart captured at 16:20 UTC
predicted 9-11 m/s at the hourly points from 18:00 through midnight. The
same-time ten-minute mean observations were 4.5-7.0 m/s (18:00: 5.9 vs 11).
The difference is in the source values, not a conversion or use of gusts.

These are receipt-time samples, not uptime percentages. The observation archive
uses batch `parameters=all`; runtime uses per-station `parameters=basic`, whose
parity was checked separately for admitted stations. This replay does not
exercise runtime polling jitter, HA timers (except the live CAP check), or
further station admission. No runtime, collector or production changes.

Provider references: [weather schema](https://api.vedur.is/weather/openapi.json),
[ten-minute parameter definitions](https://api.vedur.is/weather/parameters?url=/observations/aws/10min/latest&locale=en),
[hourly parameter definitions](https://api.vedur.is/weather/parameters?url=/observations/aws/hour/latest&locale=en),
and [HA sensor semantics](https://contributors.home-assistant.io/core/entities/sensor/).
Weather data originates from the Icelandic Meteorological Office. This review is
independent and unofficial, without provider endorsement.
