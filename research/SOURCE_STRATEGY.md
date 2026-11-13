# Source strategy and dynamic locations

Milestone 3, November 13, 2026. **Recommendation for review, not an approved
architecture or implemented HA behaviour.** Production and the collector are
unchanged. This uses the fixed November 12 snapshot from [REVIEW.md](REVIEW.md),
not a new weather collection. The archive integrity audit passed again.

Subsequent user direction: technical source/presentation decisions are now
delegated within the [build plan's agreed preferences](../BUILD_PLAN.md#user-direction-and-delegated-decisions).
The review request below records this study's original handoff, not a remaining
approval blocker. No HA features were implemented by this study.
The subsequent [temperature presentation design](HA_PRESENTATION.md) records the
source decision and bounded retention policy for the first isolated HA pilot.

## Recommendation and alternatives

Start with **one source per product, without field-level fallback**. My preferred
first increment is an explicitly selected AWS station's temperature from the
official processed ten-minute endpoint. Consider Gottvedur chart forecasts as
a separate later product; CAP alerts are independent again. Multiple API families
are acceptable when their outputs remain distinct, not blended observations.

| Strategy | Benefit | Cost / unresolved risk |
| --- | --- | --- |
| Official JSON only | Documented per-product fields, batch requests, relatively prompt AWS temperature. | Temperature at 29/36 selected physical IDs; corrected rain absent in sampled latest products, generally no automatic current condition. The reviewed weather schema has no surface forecast endpoint. SYNOP is another contract, not an automatic substitute. |
| Gottvedur only | Observation temperature at 30/36 IDs and forecast temperature at 35/40 locations; forecast icons and additional fields. | Individual observation calls; the batch endpoint is not equivalent. Long-lived stale numbers and partly unresolved measurement periods remain. Website API without a captured versioned schema. One hostname does not guarantee one upstream product. |
| XML only | Documented, batchable, observations and forecasts; forecast analysis timestamp available. | Observation temperature at 30/36 IDs but generally older; default forecast temperature at 27/40 locations and fewer fields. Documented upstream observation blending, optional modes not validated. |
| Separate product sources | Retains prompt measured temperature and a richer forecast without pretending they are one observation. | More than one client to maintain; forecast and observation locations can differ. Needs clear presentation and independent failures. **Recommended direction.** |
| Fill each missing field from other feeds/stations | More populated displays. | Requires equivalence proofs for each field, period, revision and station; hides uncertainty unless every substitution is explained. **Do not carry this into the first increment.** |

Counts mean **ever numeric in this sample**, not fresh or permanently supported.
There are 36 physical IDs plus four virtual forecast locations. Coverage is not
additive: IDs may overlap geographically or alias upstream sources. The
[temperature inventory](temperature-inventory.csv) lists the exact losses:
official ten-minute misses numeric temperatures seen elsewhere for 1, 178, 293
and 931; Gottvedur misses 3470, 3229 and 26400. No candidate provided temperature
for 31109, 51350 or 51351. Forecast coverage can change, as it did for 3470.

This deliberately gives up automatic condition/rain completion and some station
coverage initially. It does **not** require abandoning Home/person/tracker use
cases. For a front-door display, a clearly labelled nearby measurement can remain
useful alongside a separately labelled forecast. Whether that means separate
sensors and forecast-only weather entities is the next presentation review.

## Are the observation values equivalent?

The retrospective profiler joins exact station ID and source timestamp, taking
the latest saved revision. These comparisons are not simultaneous-fetch tests,
and exclude pairs where a field is missing. `n` below is the number of numeric
pairs, not the profiler's narrower `matched` (exact equality) count.

| Official ten-minute versus Gottvedur latest | Numeric pairs | Absolute difference, p95 / maximum |
| --- | ---: | --- |
| Temperature | 32,153 | 0.03 / 0.05 Celsius |
| Wind speed | 28,779 | 0.03 / 0.05 m/s |
| Gust | 28,817 | 1.83 / 16.5 m/s |
| Humidity | 25,636 | 0.5 / 5 percentage points |

Temperature differences are consistent with rounding, but that does not prove
identical processing or interchangeable delivery. Gusts are a concrete warning:
at 1474, `2026-11-06T20:00:00`, ten-minute `fg` is **0.8**, while hourly `fg`
and Gottvedur `maxWindGust` are **1.4**. The official gust definitions have
different periods. See [requests E3/E6](API_QUIRKS.md#concrete-requests-and-responses).
We cannot fill a missing ten-minute gust from the hourly product merely because
temperature usually agrees. Rain has no numeric official pairs to compare.

## Freshness sensitivity, not an expiry policy

The chronological audit now counts numeric temperatures whose age at receipt is
between zero and each trial limit. The denominator includes **all attempted
station requests**, including no-data/errors, omitted rows and missing values.
It counts repeats and does not retain a preceding value when a later poll fails.
Therefore these are poll-sampled fractions, **not time-weighted availability or
a replay of proposed sensor caching**. Early no-data backoff also altered request
opportunities. Do not use aggregate scores to declare a universally best API.

Each cell below is the percentage at **30 / 60 minutes**, rounded to one decimal:

| Station | Official ten-minute | Gottvedur latest | XML observations |
| --- | ---: | ---: | ---: |
| 1474 Urridaholt | 99.2 / 99.8 | 100.0 / 100.0 | 41.7 / 91.6 |
| 31475 Kauptun | 99.9 / 100.0 | 99.9 / 100.0 | 41.6 / 91.4 |
| 3470 Akureyri police | 93.1 / 93.1 | 0.0 / 0.0 | 0.0 / 0.0 |
| 2862 Hornbjargsviti | 82.8 / 99.9 | 66.4 / 99.7 | 41.5 / 91.3 |
| 6975 Sandbudir | 43.2 / 93.2 | 33.2 / 83.3 | 37.9 / 87.8 |
| 2693 Gjogur | 9.1 / 10.1 | 9.3 / 11.1 | 4.0 / 9.6 |

[Full results](source-age-sensitivity.csv) include 15 and 90 minutes too.
At 1474, 98.9% of official polls had a numeric temperature no older than 15
minutes, versus 60.2% for Gottvedur. At 3470 a larger age allowance does not fix
missing temperatures. At 2693, allowing 90 minutes still leaves every source
below 13%. A slower limit cannot repair an outage. The evidence supports
evaluating cadence-aware limits, **not** learning them from the longest gaps or
slowing all stations to the slowest station's cadence. Choose limits and retention
behaviour in milestone 4, then test expiry between fetches in HA.

## Can dynamic locations work without blending?

Yes, with limitations. The [location study](location-study.csv) ranks the nearest
two entries in each saved catalogue at eight [illustrative public coordinates](public_locations.json).
These are not anyone's Home/person/tracker coordinates. Latest saved catalogues
contain 300 active official AWS entries, 248 Gottvedur observation entries and
420 Gottvedur forecast entries. Membership is not a working-data guarantee.

| Example point | Nearest official AWS | Nearest Gottvedur observation | Nearest Gottvedur forecast |
| --- | --- | --- | --- |
| Urridaholt | 1474, 0.10 km | 1474, 0.10 km | 1474, 0.10 km |
| Akureyri | 3470, 0.55 km | 3471, 1.75 km | 3470, 0.55 km |
| Isafjordur | 2642, 2.62 km | 2644, 3.15 km | 2644, 3.15 km |
| Stadarskali | 2197, 12.16 km | 2197, 12.16 km | 9021, 7.09 km |
| Borgarnes | 1777, 6.97 km | 1777, 6.97 km | 9020, 0.45 km |
| Highlands | 6775, 18.24 km | 6760, 23.05 km | 9007, 7.18 km |
| Keflavik airport | 51351, 0.73 km | 1350, 1.24 km | 1350, 1.24 km |
| Offshore | 2630, 91.44 km | 2630, 91.44 km | 2630, 91.44 km |

Distances are spherical straight-line estimates, not meteorological accuracy
claims. Coordinates/elevations come from catalogues, not a terrain model. The
airport's nearest AWS entry is a cloud instrument with no temperature in our
sample. The next entry's temperature was not validated by this campaign. Near
Stadarskali the first two AWS entries are 12.16/13.16 km away, but their elevations
are about 10/200 m. Distance alone cannot decide representativeness. The offshore
example shows why the old 150 km limit must not be treated as an accuracy promise.

The CSV's `numeric_seen` is only presence evidence; `no_numeric_seen` means an
existing field profile had no numeric samples; `not_established` means no such
profile exists (unpolled or absent responses/fields). Do not read the latter as
proof a station is unsupported. Most additional nearby candidates need bounded
capability probes before a dynamic-location demonstration. A station name such
as "wind" is not a capability contract either.

Recommended constraints for that later work:

- Resolve coordinates independently from data retrieval; a person/tracker is a
  location input, not a new weather source. Missing/invalid coordinates are not
  `(0, 0)` or permission to keep weather for a previous destination.
- Select observations and forecasts independently from eligible products. Keep
  source, station, distance and measurement/valid time visible. Do not silently
  replace a missing observation field with a forecast or a different station.
- Share requests by product/station, including when Home and people coincide.
  Invalidate the previous location on movement; reject late results for superseded
  locations. These race/reload tests belong to runtime implementation, not this
  geometry test suite.
- Review a conservative distance policy, explicit station override and whether
  any station fallback is wanted. A farther station must never be presented as
  measured weather at the requested coordinate; no unverified elevation correction.

## Timezone evidence and remaining contract questions

IMO's [observation explanation](https://www.vedur.is/gogn/athuganir/sjstod/skyringar.html),
checked November 13, explicitly states:

> Athugið að athugunartími er alltaf miðaður við samræmdan heimstíma (UTC) sem er sá sami og íslenskur staðaltími (ÍST).

This states that observation time uses UTC. The page mainly describes staffed
observations, with some automatic observations; it is **not** a field-specific
timezone declaration in the modern JSON schema. Together with the captured
timestamp/receipt sequences, it supports **interpreting official observation
`time` as UTC**, while preserving its raw string and documenting that convention.
This is a reasoned recommendation, not a new claim that the schema supplies offsets.
It does not settle forecast issue times, `created_time`, or the exact alignment of
the documented one-minute temperature average. Do not invent precise averaging
start/end boundaries. That remaining boundary question need not prevent a sensor
which reports the provider's observation time without claiming an exact interval.

IMO's [data terms](https://athuganir.vedur.is/disclaimer?lng=en) describe generally
CC BY 4.0 open data unless specified otherwise, attribution of source/dataset and
license, and responsibility for processing. They do not guarantee availability,
updates or uniform accuracy. Keep the unofficial disclaimer, identify our
processing, and check dataset exceptions before release. Website access is not
an API stability or polling-rate guarantee.

## Reproduction and next decision

The audit rechecked 191,765 requests and 66,416 bodies, cutoff
`2026-11-12T10:47:55.556572+00:00`. Locally, `source-study-audit.json` and
`profiles/` are under `../vedur-api-research/analysis/2026-11-12-review/`.
Comparisons use `profiles/comparisons.json`; geometry uses `metadata.json` and
`fields.json`, catalogue request IDs 106, 187354 and 187355. The ID identifies the
saved catalogue body, not proof that its contents are current today. The generator
uses the final first-seen catalogue versions in those profiles; their body hashes
were separately checked against each job's last successful response in the
snapshot (182748, 187354 and 187355 respectively). A future analysis must repeat
that check: a provider reverting to an earlier body could otherwise be missed.

```sh
python3 -m research.audit \
  --snapshot ../vedur-api-research/analysis/2026-11-12-review/snapshot.sqlite3 \
  --archive ../vedur-api-research/data \
  --output ../vedur-api-research/analysis/2026-11-12-review/source-study-audit.json
python3 -m research.source_study \
  --profiles ../vedur-api-research/analysis/2026-11-12-review/profiles \
  --audit ../vedur-api-research/analysis/2026-11-12-review/source-study-audit.json \
  --locations research/public_locations.json --output research
```

The generator rejects mixed snapshot identities. Tests cover coordinate validity,
GeoJSON order, ranking, presence versus capability, duplicate IDs, age boundaries,
future timestamps, repeats and failed-attempt denominators. They validate research
calculations, **not** HA selection, expiry or forecast correctness.

Validation: 91 tests run, 89 passed and two HA-dependent scaffold tests skipped
because HA is not installed in this interpreter. Both CSVs regenerate identically.
Changed Python files pass Ruff; the broader research/tests lint run still reports
93 pre-existing findings in untouched files, left outside this work package.

**User review point:** approve or revise the separate-product/no-field-filling
direction and the first fixed-station temperature increment. Then milestone 4
should propose exact HA states, units, age/retention rules and request policy.
Forecast field contracts, precipitation and live dynamic-location behaviour remain
later work; none is silently admitted by this recommendation.

Weather data and catalogue metadata originate from the Icelandic Meteorological
Office. This independent analysis and its comparisons are not endorsed by IMO.
