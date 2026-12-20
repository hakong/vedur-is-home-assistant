# Accuracy-first rebuild

**Goal:** HA users can tell what a number means, which station supplied it, its unit, the period it covers, and its age. A smaller trustworthy feature set beats a full dashboard of ambiguous values.

**Now:** the core rewrite is running beside the old integration. [Milestones](MILESTONES.md) · [Release gates](research/RELEASE_READINESS.md) · [Station comparison](research/PARALLEL_TRIAL.md#december-4-to-11-station-comparison)

## User direction and delegated decisions

- Keep the last valid measurement briefly, with its original time. Then mark it unavailable. Re-fetching a row never makes it newer.
- Select nearby stations conservatively for Home, people and destinations. Show the chosen station and allow an override.
- Separate measurements, forecasts and derived values. Never turn missing, invalid or stale data into zero, or silently swap sources.
- Support both clean setup and an in-place upgrade from 0.1.12. Preserve compatible entities without reusing IDs for different quantities. Measured gusts are in scope; forecast gusts are out.
- Agents may choose and revise sources, units, freshness, caching and architecture based on evidence. Ask about material changes to user-facing meaning or scope. Production, push, merge and release still need explicit authorization.

## Work method

```text
question -> saved source evidence -> value contract -> replay/regression
         -> bounded HA check -> decision (ship, revise, or defer)
```

The earlier plan and audit were written by a less capable model. Challenge them against raw captures, provider definitions and the HA contract. Document significant corrections, not a diary. End each increment with evidence, uncertainty and a next step.

| # | Work | Complete when |
| --- | --- | --- |
| 1 | Audit the archive and legacy bugs | Reproduce examples and identify where the archive cannot answer a question. |
| 2 | Classify APIs and stations | Pin identity, units, valid times, aggregation periods, coverage and reporting cadence. Find exceptions without treating them as universal. |
| 3 | Compare source strategies | Test one-source and labelled multi-source options, for fixed and moving locations. Check that fallbacks really mean the same thing. |
| 4 | Define HA presentation | Specify values, units, freshness, provenance, diagnostics and the outcome for null vs zero. |
| 5 | Prove a small end-to-end slice | Raw reply -> parser -> coordinator -> actual HA state. Test revisions, time skew, missing, retry and expiry. |
| 6 | Add basic observations | Admit temperature, moisture, wind, gusts and pressure only with reviewed definitions and replay coverage. Validate sparse and slow stations. |
| 7 | Treat forecasts and rain separately | Preserve original forecast times. Verify precipitation windows and completeness. Do not invent hours or derive summaries without enough evidence. |
| 8 | Add locations and CAP | Test moving sources, station switches and overrides; test active/upcoming warnings, updates, cancellation, expiry and outages. |
| 9 | Check release readiness | Verify stock HA UI, units and diagnostics; test fresh install, coexistence and rollback; compare live results to the collector before public release. |

**Regression checks:** rain windows and units (legacy #4), forecast day/night and icon provenance (legacy #5), same-timestamp revisions, null versus zero, wrong station, delayed or future-dated data, and time/cache replay after an outage.

## Evidence

- [API research](research/README.md), [examples and quirks](research/API_QUIRKS.md), [source decisions](research/SOURCE_STRATEGY.md).
- Original local review: `../vedur-api-research/analysis/2026-11-08/REPORT.md`. Keep bulk archive data private; share only public, necessary fixture excerpts.
- [IMO observation schema](https://api.vedur.is/weather/openapi.json) · [HA sensors](https://contributors.home-assistant.io/core/entities/sensor/) · [HA weather](https://contributors.home-assistant.io/core/entities/weather/)
