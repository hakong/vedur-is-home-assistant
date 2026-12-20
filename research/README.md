# API research

Provider evidence, offline replays, and tools for validating the integration. For current behavior and setup, see the [user guide](../docs/usage.md).

| Start here | Use it to find |
| --- | --- |
| [API quirks](API_QUIRKS.md) | Concrete responses, traps and how the integration handles them |
| [Source strategy](SOURCE_STRATEGY.md) | Why observations, forecasts and rain stay separate |
| [Products](PRODUCTS.md) and [stations](stations.json) | Endpoint catalogue and sampled stations |
| [Website cutover](WEBSITE_LAUNCH.md) | What moved to `www.vedur.is` and the four-week follow-up |
| [Measurement coverage](OBSERVATION_COVERAGE.md), [forecast times](FORECAST_HORIZON.md), [rain comparison](RAIN_COMPARISON.md) | What the replies do and don't establish |

The [v0.2.1 archive](https://github.com/hakong/vedur-is-home-assistant/tree/v0.2.1) preserves the original plan, milestones, pilot reports, and release rehearsals.

## What was collected

The November 1–15, 2026 campaign sampled **36 physical stations and four forecast-only sites**. The set spans regions, operators, sparse stations and ambiguous station names.

| Product | Nominal cadence |
| --- | --- |
| Official AWS/SYNOP, XML and website observations | 5 min |
| XML and website forecasts | 15 min |
| Detailed rain (eight sites in first campaign) | 15 min for current hour; hourly for previous hour |
| CAP | Active: 5 min; recent history: hourly; detail: once per discovered version |
| Metadata | Daily; website maps every 6 hours |

## What the evidence can prove

- Raw response bodies, request times, headers, failures and unchanged replies are saved locally with a SQLite index. Payloads are not converted or corrected.
- Polls bound first-seen time, not exact publication time. Offset-free times were indexed as UTC; originals are retained. Reporting periods need separate evidence.
- Requests were serial, at least two seconds apart, with backoff on service failures or rate limits.
- Until November 2, 11:30 UTC, a website no-data reply delayed 16 jobs; the `observation_sampling_policy` event marks the correction. Treat earlier coverage as undersampled.
- CAP included a two-week historical seed. Disappearance is not cancellation, and an empty success is not an outage. The archive does not cover every lifecycle case.
