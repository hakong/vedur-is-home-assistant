# Milestone 5: fixed-station temperature pilot

November 13, 2026. Implemented and demonstrated in isolated Home Assistant
2026.11.0, Python 3.14, Podman. Production and the collector were not modified.
This is a bounded prototype, not a release or a migration of legacy entities.

## What now runs

```text
official /observations/aws/10min/latest?station_id=1474&parameters=basic
  -> bounded HTTP/JSON adapter
  -> strict station/time/value parser
  -> one measurement cache with original time and non-renewable deadlines
  -> HA Temperature + Temperature observation time + Temperature data status
```

There is no field/source/station fallback, forecast substitution, weather entity,
precipitation or long-term statistics. Native temperature is Celsius; HA's unit
override works. Normal recorder history is receipt-time display history.

The shared push coordinator uses HA lifecycle/event helpers and one in-flight
request. It does not inherit `DataUpdateCoordinator`: transport health and cached
measurement availability are separate, and expiry must run during request failures.
Polling is 5 minutes plus 0-30 seconds; successive errors back off 5/10/15 minutes.
Longer valid Retry-After hints win. Manual refresh/reload cannot bypass the
in-process deadline. A full HA restart allows one immediate request, not a retry loop.
HTTP timeout is 20 seconds; decoded bodies are bounded to 2 MiB.

Expiry timers use both UTC and monotonic deadlines. Already expired samples do not
revive after a clock rollback. Wall-clock jumps forward are also checked every
30 seconds; this is a bounded detection delay, not an instantaneous guarantee.
Timers, requests and subscriptions stop on unload and HA shutdown.

## Future timestamps: corrected policy

The earlier research sketch rejected every positive offset. That was too strict
for a practical client with possible clock skew. The implemented pilot accepts
**up to 120 seconds ahead**, preserves the source timestamp, exposes
`timestamp_ahead_seconds`, and starts its lifetime no later than first receipt.
Repeated bodies and same-time corrections cannot extend that lifetime.

The tolerance is an engineering allowance, **not measured provider clock error**.
Larger future offsets remain invalid for this processed ten-minute observation
product. The archive's hourly records arriving tens of minutes before their label
are a different, provisional period product, not evidence to accept such offsets
as current ten-minute measurements. Forecast valid times are a separate contract
and are naturally allowed in the future. The 1474 ten-minute sample had zero
future numeric timestamps, so this change does not alter its archived results.

## Evidence and coverage

| Check | Evidence / outcome |
| --- | --- |
| Raw HTTP -> parser -> real HA state | Local aiohttp fixture server, actual HA config flow/platform/entity registry; not mocked sensor outputs |
| Captured late temperature | Real 3470 null-to-10.1 response pair at unchanged time and original receipt times; only station ID remapped to route the fixed-1474 pilot |
| Full archived sequence | Actual pilot parser/model replay, 3,022 polls at seven stations; results match the design-sketch state counts |
| Misleading HTTP 200 | Provider error envelope leaves startup temperature unavailable; later valid null is unknown, not zero |
| Errors and recovery | Synthetic 503, Retry-After, timeout, malformed JSON and oversized body; backoff resets on well-formed missing data |
| Freshness | Timed expiry still fires with a hung request or hour-long Retry-After; original observation time stays visible |
| Revisions | Same-time numeric corrections retain expiry; explicit same-time null withdraws the sample; late field recovers |
| Other times | Newer null does not retimestamp the cache; out-of-order and large future records do not replace it; small skew preserved/flagged |
| Lifecycle | Single-flight requests, unload cancellation, reload throttling, stable IDs and unit overrides; restart with failed API does not restore a number |
| Live demo | 1474 returned -1.2 C, observation 2026-11-13 21:10 UTC, expiry 21:40; HA showed these separately from fetch at 21:20 |
| Browser | Stock entities card rendered temperature, relative observation age and status; no card errors; local screenshot only |

[Replay output](pilot-temperature-replay.json) is poll-time classification, not
time-weighted uptime or a replay of the new polling schedule. It verifies raw
body hashes, but does not independently certify instrument accuracy. Slower
comparison stations are not supported by the pilot's 20/30-minute limits.

The HA tests run with `--network=none`; their HTTP server is loopback-only.
They replace HA's mDNS-aware session factory, not the API/parser/model or HA sensor
implementation. Clock jumps and faults are synthetic, not claimed provider captures.
Research tests and runtime tests remain separate, and no exhaustive combination
coverage is claimed. Full suite: **122 tests, all passed in the pinned container**.
Existing research SQLite cleanup warnings and HA warnings remain test-harness
noise, not evidence of an observation failure; do not describe this as warning-free.

Reproduction entry points (run with HA 2026.11.0 installed):

```sh
python -m unittest discover -s tests -q
python -m research.replay_pilot_temperature --snapshot SNAPSHOT --archive ARCHIVE --output REPORT
```

## Deliberate limits and next work

- Only station 1474 is configurable. Identity metadata is validated at setup and
  saved as a snapshot. Config-flow metadata requests cache for 24 hours and honour
  failure throttling; automatic metadata refresh for an existing device is deferred.
- The original milestone-4 sketch remains historical research; the pilot's
  two-minute skew rule and monotonic deadlines supersede its strict future rejection.
- The prototype has no general station-cadence policy, migration, mobile UX suite,
  long-running HA pilot study or cross-version compatibility guarantee.
- Historical issues #4 (rain), #5 (conditions) and #9 (pressure) remain field-specific
  regression obligations before those fields are implemented. This temperature
  milestone does not close them. Manifest URLs and HA registry usage are exercised
  in the actual runtime rather than assuming old integration code is compatible.

Next bounded task: independently review the implemented cache/lifecycle boundary,
then deepen the humidity/dew-point contracts from captured data before adding those
fields. Do not broaden station selection, dynamic locations or forecasts yet.
The local pilot is `vedur-rewrite-pilot`, localhost port 8126; its config, credentials
and screenshot stay ignored under `config/`. No GitHub push or release was made.
