# Release Readiness

**Status:** RC10 is an opt-in HACS candidate. Fresh install required for users switching from 0.1.x. Verify [official hourly rain](RAIN_COMPARISON.md#source-decision-after-rc7) and slow-station availability across HA restarts before stable.

| Ready | Still a release decision |
| --- | --- |
| Grouped setup, fixed and moving locations, hourly forecasts, completed-hour rain, and optional CAP | How to distribute an explicitly fresh install without surprising existing HACS users |
| Local brand assets, code license, offline CI, HA 2026.10+ baseline | Review availability at stations that switch reporting intervals |

## RC8 rain check

Collector only, Dec 17 23:00 to Dec 18 10:00 UTC: **172** complete official totals captured by 20 minutes past the hour. All **33** with six independently captured ten-minute amounts matched within rounding. The other 139 lack a complete comparison, not evidence of agreement or disagreement. Check Recorder separately against official totals, never website amounts.

## Mixed Forecast Steps

- rc6 returns original one-, three-, and six-hour times through both HA forecast actions; no filling, and only verified one-hour rain amounts.
- Archive and first Home smoke: **99 future points**, previously 70 in the tested archive. **492 tests** and stock Chromium check passed on HA 2026.11.0; focused action tests passed on 2026.10.0.
- Production comparison verified Dec 5 at **08:38:59 UTC** after validation and one restart: rc6 from `f28d3ac`, 22 locations loaded, both legacy entries intact.

## Station Coverage After the December 4 Audit

| Case | Fix and check |
| --- | --- |
| Bústaðavegur 1475 absent from website map | Try the direct product ID with identity validation. It returned a complete **0 mm** hour. |
| Básar 6237 reports most fields hourly | Learn after three regular, consistent intervals; bounded expiry of at most 70 minutes. Don't learn from gaps or repeats. |
| Básar missing 17:10 for the 18:00 rain hour | Extra retry near :50 for partial replies. Keep unknown if still missing; the website had no total either. |
| Fixed station lacks a forecast | Don't advertise hourly support for an observation-only station. |

## Hourly Precipitation Diagnostics

One Urriðaholt hour first had five detail rows, then six. Production recorded **0.3 mm** at its :35 retry; the archive does not show HA's earlier response. Request/interval diagnostics now explain missing rain without inventing a reading. Fixed devices show the provider under Service info.

## Grouped Weather Setup

One weather service holds locations, with bulk selection, native map search and pin, Home and people, and tracker retargeting. Bulk setup offers an optional Area picker per device; adding to an existing service confirms all new stations. Alerts stay separate. Direct product responses, not map membership, determine whether a configured fixed station can report.

## Forecast Condition Fallback

Since rc7, locations use the labeled forecast icon closest to now within one hour. Staffed reports came only every few hours and often lacked a usable condition.

## How the Candidate Evolved

| Build | Main change |
| --- | --- |
| rc1 | Catalogue discovery, scoped sources, explicit reinstall boundary |
| rc2 | Direct fixed lookups survive map omissions; simplified setup, temperature-first location selection and retargeting |
| rc3 | Restored Home and people, bulk/place/map setup, forecast lookup and fixed measurement statistics |
| rc4 | Grouped setup and labeled forecast icon fallback |
| rc5 | Cadence learning, incomplete-rain retry, direct rain lookup and diagnostics |
| rc6 | Original mixed-step forecast horizon |
| rc7 | Withhold unverified zero rain; clarify station lookups and the forecast-based current icon; add opt-in person-following alerts |
| rc8 | Use official completed-hour rain without a website fallback; keep the richer website forecasts |
| rc9 | Improve location setup and GPS freshness, remember confirmed station schedules across restarts, and skip unchanged forecast notifications |
| rc10 | Show station capabilities and recent readings in setup, combine map search and pin, confirm bulk additions, and keep fresh alerts during reconfiguration |

Compared with legacy: no website/forecast fill for missing AWS fields, no XML fallback, no derived daily/twice-daily summaries, and no rain intensity entity. [Exact presentation](HA_PRESENTATION.md) · [Prior issue review](CORE_READINESS.md#legacy-issue-review).

## 9A: Presentation and Units

Moving and fixed entities preserve raw quality evidence, source times, and native units. HA unit overrides don't change shared data or cause more requests.

## 9B: Stock-Card Browser Acceptance

[Chromium harness](../tests/browser_acceptance.py): desktop/mobile emulation, cacheless load, reconnect, latency, expiry, recovery, reload. Not a native companion-app test. HA's [forecast renderer](https://github.com/home-assistant/frontend/blob/20261028.4/src/data/weather.ts) can hide lists with fewer than three points; don't manufacture more.

## 9C: Live Smoke and Upgrade Boundary

Validated a disposable installation against public endpoints. The rewrite refuses legacy entries. Do not publish it as a normal HACS upgrade. For rollback, restore matching old code **and** configuration.

## 9D: Sustained Isolated Pilot

Live HA saw late Reykjavík fields recover, person/tracker moves shed old readings, Blönduvirkjun consistently had no forecast, and CAP's empty 204 feed stayed healthy. Separate [CAP run](CAP_PILOT.md#november-24-25-wind-warnings) exercised live warning onset and expiry.

## 9E: Tagged Rollback Drill

[Offline drill](rollback_drill.py): on HA 2026.10 and 2026.11, restoring the v0.1.12 backup brought back all 21 entity IDs, the disabled sensor preference, dashboard references, and Recorder rows. Uses disposable backups, not HACS transport or HA backup import.

## 9F: Setup and Reconfiguration

Stock flow passed on HA 2026.10 and 2026.11. Mobile-width, cache-disabled override retained all 11 Home entity IDs. Duplicate Home setup rejected. Override changes now reuse fresh station data without losing age or re-fetching.

## Request Budget

- Per upstream hostname: at most two request starts per second and three in flight, including during HA startup.
- HTTP 429 pauses that host for `Retry-After` (60 seconds if absent or unusable). Queued requests defer without sending; existing product retries resume them. The other host stays independent.
- Measurements, hourly rain and CAP share the official API budget. The forecast map and chart share the website budget. Unrelated integrations, including older Vedur installs, are not covered.
