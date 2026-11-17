# Forecast parser and cache

Milestone 7B, November 15, 2026. Pure code and offline verification, not an HA
forecast entity or deployment. The observation/CAP pilot and production are unchanged.

## Implemented boundary

- Separate Gottvedur chart product; requested station, valid time and model label
  retained. Model issue time remains explicitly unknown.
- Celsius temperature/dew point, percent humidity, m/s wind, guarded bearing and
  the 19 reviewed exact icon mappings. No precipitation, pressure, probability,
  gust inference, XML fallback or observation filling.
- Identical full-row duplicates collapse; conflicts (including deferred fields),
  malformed times, unordered series and provider error envelopes reject the
  response atomically. Individual bad/missing values do not erase other fields.
- Immutable points preserve raw time/icon and numeric rejection diagnostics.
  Missing/null/invalid/unmapped remain distinct. A successful revision replaces
  missing fields rather than carrying values over from an older forecast.
- Actual point spacing survives. The hourly view stops at the first non-hourly
  gap; no interpolated or repeated hours. A first point more than 62 minutes ahead
  makes the near-term view unavailable. This is a coverage guard, not permission
  to label the next forecast point as a current observation.

## Two independent clocks

| Limit | Behaviour | Why |
| --- | --- | --- |
| 60 minutes since last successfully parsed check | Failures can retain the prior forecast only until this limit; checks do not extend content age. | Do not mask a broken connection for the full forecast-content allowance. |
| 4 hours since first acceptance or meaningful future-point change | Identical replies, elapsed-point trimming and deferred-field-only changes never renew it. | Detect a stuck feed while accommodating the observed roughly three-hour substantive changes. |

These are conservative integration policies, **not provider guarantees or model
age measurements**. A changed future value/model or newly supplied future time
renews the content allowance; a change only in past points does not. Withdrawal
of points takes effect immediately without itself renewing the allowance. Empty
responses clear the view and preserve one comparison baseline so an identical
return cannot simply restart its lifetime. The cache holds at most one response
and one bounded comparison baseline, not an ever-growing revision history.

Late request completions cannot overwrite newer results. Wall/monotonic clock
checks prevent backwards adjustments reviving elapsed points or expired leases.
Restart starts empty. There is no persistent cache, network client, scheduler or
HA entity yet; the next coordinator must schedule expiry independently of polling.

**Unavoidable limitation:** on startup we cannot detect an old model run that
still contains plausible future points. Nor can we identify a provider reverting
to an older run when its future values differ. A meaningful change is evidence
of changed content, not proof of newer modelling. Do not call this model freshness.

## Evidence and tests

[Replay result](forecast-replay.json): every full saved chart response at 1474,
31475, 3470 and 3229, **4,032 polls** in the fixed November 1-12 snapshot, through
the actual parser/cache. Numeric source lineage, future valid times, both age
limits and hourly spacing are asserted. This is sampled behaviour, not uptime
or proof of meteorological accuracy. None of these four streams failed transport
in the snapshot; outage handling is tested synthetically.

| Station | Available polls | Missing polls | Result |
| --- | ---: | ---: | --- |
| 1474 | 1,008 | 0 | All admitted values retain original source numbers |
| 31475 | 1,008 | 0 | No substitution or artificial gaps |
| 3470 | 181 | 827 | Later arrival of coverage preserved |
| 3229 | 0 | 1,008 | Empty stays missing, not nearby weather |

The initial two-hour content limit expired 189/1,008 polls at 1474 and 188 at
31475. Meaningful-change gaps reached 3.25 hours, versus the much shorter body
change gaps in 7A (which include trimming). This evidence motivated four hours,
not a looser limit chosen merely to conceal errors. The replay accepts
`--content-max-age 7200` to reproduce the stricter trial; the default is 14400.
Nonempty hourly prefixes contain 67-70 actual points in this sample.

Run `research.replay_forecasts` with `--snapshot`, `--archive` and `--output` as in
the 7A study. It verifies archived body hashes and sizes; no live queries occur.
Tests use original excerpts with provenance plus labelled synthetic mutations:
conflicts, invalid values/times, unknown codes, failures, withdrawals, revisions,
unchanged horizons, clock corrections, late replies and station isolation.
These are parser/cache tests, **not end-to-end HA forecast acceptance**.

Verification: **253 tests passed**, including 32 new parser/cache regressions, in
the pinned HA 2026.11.0 image with external networking disabled. Changed Python
files pass Ruff. Existing framework/research resource warnings remain.

## Follow-up

[7C1](FORECAST_PRECIPITATION.md) now admits amounts in mm for adjacent whole-hour
IG forecast points. The initial precipitation exclusion above describes 7B.
Validated IG rain revisions count as content changes, independently of whether a
preceding point currently establishes the interval. Trimming/restoring that
context cannot renew the lease. The replay now checks amount lineage/boundaries
too, with unchanged availability and content-change gaps.

## Next

November 17 follow-up: [full-campaign validation](FORECAST_HORIZON.md) supersedes
the four-station evidence scope above. Content changes now renew the hourly lease
only when they affect its publishable sequence; later ECM-only revisions cannot
mask frozen hourly data. All other limits remain unchanged.

7C2: establish observed precipitation intervals/units independently; retain unknown
where the evidence cannot establish a contract. Before HA exposure, implement and test
transport/backoff, independent expiry scheduling and forecast-only presentation
(including no measured-looking future current state). Audit provider daily
summaries before choosing them or deriving our own. No production changes,
push or release is authorized by this work package.
