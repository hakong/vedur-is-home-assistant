# Full-campaign forecast validation

November 17, 2026. Core follow-up to milestone 7; no UI, deployment or new source.

## Evidence

The completed November 1-15 campaign contains **53,760 chart polls at 40
locations**, 1,344 per location. All polls replay through the actual parser/cache
in receipt order, including repeats, empty replies and failures. Raw archive
bodies are checked against their saved sizes/hashes. The separate structural
audit counts each distinct station/body pair once and deduplicates overlapping
rows: **16,332 bodies, 1,576,003 points**. These are overlapping forecasts across
revisions, not independent predictions or an accuracy score.

Results: [parser/cache replay](forecast-full-replay.json),
[raw-field inventory](forecast-full-inventory.json). Earlier November 12 reports
remain unchanged. Reproduce with `research.replay_forecasts --all-stations` and
`research.forecast_study`, using the final local snapshot
`data/2026-11-16-core-review/index.sqlite3` and collector archive.

| Question | Captured result | Decision |
| --- | --- | --- |
| Does every selected location have a forecast? | 34 locations supplied forecasts throughout, apart from four transport failures. 3470 alternated between 287 populated and 1,057 empty replies. 931, 3229, 26400, 51350 and 51351 were always empty. | Empty withdraws the product; no neighbouring/source substitution. This is not automatic station admission. |
| Is the full horizon hourly? | 1,117,959 IG points, followed by 458,044 ECM points. Adjacent steps are IG 1h, IG-to-ECM 3h, then ECM 3h/6h. | Keep actual times; publish only the contiguous hourly prefix. No interpolation or repeated values. |
| How long is that prefix? | Usually 67-70 future points. Sandbudir 6975 reaches 46. | Determine it from each response, never a fixed three-day count. |
| Can later humidity be filled? | Every ECM humidity is null; IG humidity is numeric in this sample. | No carry-forward or calculation from other fields. |
| Are conditions/bearings complete? | Same 19 reviewed icon codes. 252 ECM bearings are out of range; 9,168 other bearings have zero wind. | Exact icon mapping; unsupported remains unknown. Suppress invalid/calm bearings, retain speed and other fields. |
| Are there a run time or rain probability? | Neither is supplied in these chart payloads. | Check/content times are not model issue time; probability remains unsupported. |
| Can all rain numbers be exposed? | Numbers are present, but presence does not establish their accumulation window. | Only adjacent whole-hour IG amounts are admitted; longer/first periods remain unknown. No daily totals. |
| Were outages exercised? | Connection reset, two read timeouts and a TLS hostname mismatch: requests 70866, 96521, 173511 and 219543. | Retain only within existing age limits, preserve failure status; never bypass TLS verification. |

No malformed-success bodies or conflicting overlaps appeared in this selected
chart campaign. Synthetic tests remain necessary for those cases; the other
products' observed error envelopes must not be attributed to this endpoint.

## Concrete boundary and revision

Two complete responses for [station 1474](https://www.gottvedur.is/api/forecasts/highChart/?stationId=1474)
are preserved in [the fixture](../tests/fixtures/forecast-horizon.json):

| Archive request | Future point | Temperature / wind / RH | Last hourly IG point |
| --- | --- | --- | --- |
| 240233, November 15 about 02:00 UTC | November 15 03:00 | -6 C / 2 m/s / 65% | November 17 21:00 |
| 240428, November 15 about 02:15 UTC | Same valid time/model | -5 C / 3 m/s / 62% | November 18 00:00 |

The latter response starts ECM at November 18 03:00. Its rain amount cannot fill
the missing 01:00/02:00 hours, and its null humidity cannot inherit the last IG
value. The hourly prefix grows from 67 to 70 points; 68 existing future points
also change. The model name is not an immutable run identity.

Request **75087**, 6975 at November 6 02:30 UTC, still includes points beginning
November 5 05:00. After elapsed points are removed, only 46 hourly points remain,
ending November 8 00:00; ECM starts at 03:00. This is not by itself proof of stale
values: IG content was still changing. Do not infer model age from the first row
or manufacture the missing horizon.

## Cache correction

Review exposed a **synthetic but real code defect**, not a demonstrated archive
failure: changes solely to the later non-hourly ECM points could renew the lease
on an unchanged hourly forecast. Now only substantive changes in the publishable
hourly sequence renew its four-hour content allowance. Successful checks still
have their independent one-hour allowance. The complete comparison baseline is
retained so an already-known later point becoming first cannot appear new.

Tests hold hourly values unchanged while revising ECM repeatedly. HA must expire
the hourly product after four hours, notify subscribers and recover only after a
meaningful hourly change. Full-response tests separately validate captured
revisions, moving model boundaries, native-to-HA values and no fake current state.
The null-rain mutation is explicitly synthetic: unknown stays absent, while a
neighbouring genuine zero remains zero.

Verification: **383 tests pass** in offline pinned HA 2026.11.0, including ten
new regressions. Ruff and changed-file formatting checks pass; existing HA/research
warnings remain. Replaying all 53,760 polls after the fix yields **45,979 available,
7,777 missing and four retained** results, with no content-expired gaps. Per-station
availability counts are unchanged from before the fix; the maximum interval
between substantive hourly changes is about 3.26 hours. Parser field counts agree
with the independently audited raw model-point counts. This verifies replayed
behaviour, not future availability, real-world weather accuracy or model issue age.

## Remaining boundary

Longer-period temperature/wind/conditions are parsed without invented resolution,
but are not published as hourly or derived daily forecasts. There is no finding
here that HA could never display irregular timestamps; this is the conservative
contract of this pilot. Before expanding, define a truthful longer-period product,
its own content-age policy, accumulation boundaries and presentation. The chart
still cannot prove model-run age, especially at startup or after a rollback.

November 22: core review reproduced two additional synthetic paths that renewed
unchanged hourly content: a partial reply dropped valid times from the comparison
baseline, and a changed raw rain number could count despite its unknown interval.
Omitted future points are still withdrawn immediately from display, but remembered
for comparison until their valid time passes. Rain can renew the lease only when
two readings for the same verified interval differ. The baseline is bounded;
overflow is a failed check rather than a partial replacement. A final-owner
reload or reacquisition also preserves the comparison and its age, but needs a
new successful check before showing any forecast. Full restart still loses
that in-memory comparison.

The 53,760-poll replay has the same per-station availability counts and raw field
inventory after the content comparison fixes. The new reload regression uses
synthetic time progression and unchanged weather replies, not claimed as a
captured provider incident. The [core review](CORE_READINESS.md) tracks coverage
and release gates. Observed rain remains [deferred](OBSERVED_PRECIPITATION_FINAL.md).

## Pressure, gust and condition follow-up

November 24. The [station forecast page](https://www.vedur.is/en/vedur/spar/1474/)
ships a chart label for pressure in hPa, and its chart uses the response's
`pressure` at each point's valid time without scaling. The field is present
on both reviewed models (1,576,003 points in the November 1-15 inventory).
For example, [the post-launch capture](../tests/fixtures/post-launch-forecast.json)
reports `1002` at 23:00 UTC on November 22 for station 1474. The integration
now returns it as native forecast pressure and lets HA convert units. The
chart does not specify the reference level; do not label it station or
sea-level pressure, or populate current pressure from it.

No gust field appeared in the 1,576,003-point inventory or in 216 distinct
post-launch chart bodies for the four supported forecast locations (25,436
rows, campaign requests through 35215). Measured gust remains available
from the official ten-minute observations. Wind speed is not a forecast gust.

The legacy issue #5 fix (`5c57eed`) is the regression baseline. All 35 exact
website icon mappings are preserved, including light showers, drizzle,
fog, hail, thunder, and the provider's wind-only `Storm` icon (Icelandic:
`Rok`). Explicit day/night codes remain authoritative. No fixed-hour
rule, substring guessing, XML fallback, or default to `exceptional` for
unknown codes. Real dust icons map to `exceptional` as before.

Verification: 429 offline tests on HA 2026.11.0 and 101 focused tests on
2026.10.0 passed. All 53,760 pre-launch polls kept the same per-station
availability counts; the 2,320-poll post-launch replay still reproduced the
35 content-expired samples and their recovery. Pressure alone can renew the
cache only if a published hourly point changes.

**Observed condition:** the six supported stations with website latest rows
through request 35215 all had null icons; the other two returned no usable
website rows. Real icons appeared at 1, 178 and 293, but their source times
are not reliably identified by `observationTime`. For [station 1](https://www.vedur.is/api/observations/latest/?stationId=1):

| Archive request | Source time (UTC) | Reported condition |
| --- | --- | --- |
| 28391 (official SYNOP) | Nov 24 06:00 | `w: 80`, slight rain showers |
| 28546 (website latest) | 06:00 | `LightRainShowersNight` |
| 28816 (website latest) | 06:10 | `LightRainShowersNight` |
| 29544 (website latest) | 07:00 | `LightRainShowersNight` |
| 29804 (website latest) | 07:10 | `null` |

This is consistent with carrying forward the 06:00 report, not with an
independently timestamped condition at 07:00. Evaluate a separate SYNOP
observation using its own station ID, code, and original time. Never alias it
to a nearby AWS instrument or use a forecast icon as a measured condition.
The captured SYNOP codes also include rain in the preceding hour (`21`)
and precipitation visible nearby (`15`/`16`). None says it is raining at
the station now. In the November 1-15 archive, non-null `w` appeared at 69
of 112 report times for station 1, 32 of 112 for 178 and 28 of 71 for 293.
None of those IDs is an admitted AWS station. A SYNOP condition must
therefore be a separate product, with its own availability and age.

## Post-launch expiry

November 23, 12:36 UTC snapshot: 2,320 chart polls across 40 locations. The
[receipt-ordered replay](replay_forecasts.py) found **35 expired station forecasts
in one shared round**, not 35 separate incidents. Each still had a successful
provider response, but no changed publishable hourly points. Every affected
location recovered at its next poll, about 15 minutes after expiry was first
observed and 30 minutes after the calculated content deadline. For 1474, the
expiry/recovery requests were 6591 (06:34:49 UTC) and 6780 (06:49:48 UTC).

### November 27 fixed forecast additions

Krossanesbraut (3471) and Bakkagerði (4380) each had 461 post-launch chart polls
in the 17:21 UTC archive replay, with 460 available and one expiration during
the shared November 23 unchanged-content event. Both recovered at the next
changed receipt. Each returned an hourly prefix of 66-70 points on available
polls. Direct request IDs 102846 and 102853 supply the [HA regression fixtures](../tests/fixtures/direct-forecast-admission.json).
The station-specific route gives its own fields, not values borrowed from a
nearby observation station. Only the fixed hourly forecast picker expands;
automatic selection and location overrides stay unchanged in this build.
The two additions were not deployed during the production comparison.
The same episode counter found **none in 53,760 pre-launch chart polls**.

A hypothetical six-hour limit avoids this incident on the same snapshot. That
does not establish an acceptable model age: the provider supplies no model issue
time, and a longer allowance would also keep truly outdated forecasts visible.
Keep the four-hour limit and track recurrence and recovery in the ongoing capture.
The full episode records and sensitivity output are in
`data/2026-11-23-parallel-review/`. These are poll samples, not a live uptime metric.
