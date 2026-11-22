# Milestone 7: bounded forecast acceptance

November 15, 2026. **Complete for the scope below**, not a production release.
Production, the persistent observation/CAP pilot and collector remain unchanged.

## What now works

The isolated setup flow offers separate **Hourly forecasts** for reviewed IDs
1470, 1474, 31475, 3470 and 3229. Coverage can be missing: selecting 3229 does
not silently switch to another location. Forecast devices are separate from
observation instruments, with stable product/station identities.

Each entry creates a forecast-only `weather.*` entity and an always-readable
diagnostic status sensor. Healthy weather state is intentionally **unknown**:
there is no current measured condition/temperature in this product. The forecast
action still works. The diagnostic sensor distinguishes available, retained,
missing, expired, near-term gap, waiting and error, even when HA suppresses extra
attributes on an unavailable weather entity. Names, attribution and flow text
explain this separation. No observed value is replaced with a forecast value.

`weather.get_forecasts` supports **hourly only**, from the consecutive hourly
prefix of original chart points. Celsius, m/s and interval mm are native units;
HA applies users' unit overrides and its normal display rounding. Provider icons
are mapped exactly; missing/unmapped remains unknown. Precipitation is omitted
unless the preceding one-hour interval is admitted. Its endpoint is the forecast
datetime, explicitly described in attributes; temperatures/wind remain values at
that point, not shifted to a different timestamp to suit the rain interval.

The [HA weather contract](https://contributors.home-assistant.io/core/entities/weather/)
provides the native-unit conversion and forecast subscription API. Custom cards
may hide unknown-state entities or assume different precipitation periods; their
visual behaviour remains a release/pilot check, not something this implementation
can guarantee from action-level tests.

## Requests, failures and expiry

- One bounded chart GET per entry every 15 minutes plus 0-30 seconds jitter.
  Concurrent refreshes share the in-flight request; forecast actions and
  subscriptions read memory, not the network. Unique entries prevent duplicate
  station configuration through the flow.
- Failures retry after 5, 10, then 15 minutes, respecting longer `Retry-After`.
  No internal retry loop, XML fallback, redirects or observation filling. Body
  size is capped at 2 MiB and total timeout at 20 seconds. HTTP-200 provider error
  envelopes, malformed JSON and invalid chart structures remain failures.
- A successful empty reply withdraws the forecast and uses normal polling,
  rather than escalating as a server failure. A failure may retain data only
  within the [independent one-hour check/four-hour content limits](FORECAST_PARSER.md).
- A separate 30-second callback updates horizon/expiry and notifies forecast
  subscribers without fetching. Service reads check validity immediately;
  displayed-state invalidation can lag a boundary by at most 30 seconds while
  the HA event loop is operating normally.
- Final-owner reload preserves the request gate and original content comparison,
  but starts without a publishable response. A new successful check is required,
  and an unchanged response cannot extend the content's lifetime. A full HA
  restart starts empty. Reload may remain unavailable until its quiet period ends.
  Unload/shutdown cancels pending work, timers and subscriptions.

## Deliberate deferrals

| Capability | Disposition / condition for reconsideration |
| --- | --- |
| Observed precipitation | [7C2 receipt-time evidence](OBSERVED_PRECIPITATION.md); need complete wet-period/revision evidence or a stronger provider contract. No counter-as-amount/rate substitution. |
| Forecast 3/6-hour rain, first/gapped intervals | Need defensible period boundaries, not just the gap between supplied points. |
| Daily/twice-daily summaries | Provider daily totals may cover only remaining hours and have a different horizon. Audit period completeness before exposure; do not derive new icons/totals now. |
| Probability and forecast pressure | No verified probability product or pressure-reference contract admitted. |
| Current condition from forecast | Not a measured condition; do not populate observation-like current state. |
| XML fallback/solar inference | Not required for the selected Gottvedur icon product. Unknown provider codes stay unknown. |

## Verification

**291 tests pass** in HA 2026.11.0 with external networking disabled. Fifteen new
forecast runtime cases use real loopback HTTP, the setup flow, registries, native
HA unit conversion and `weather.get_forecasts`. They cover captured 1470 rows
without changing their values/timestamps, synthetic null/schema/HTTP/timeout
faults, subscriptions, expiry without polling, clock rollback, reload gates,
duplicate entries, empty station isolation, bounded retries and cancellation.
One further scaffold test rejects malformed/legacy-like forecast entry data.
The existing 4,032-response archived parser/cache replay remains applicable.
Existing HA/research resource warnings remain; new files pass Ruff.

These are end-to-end backend acceptance tests, not a new persistent deployment,
mobile screenshot validation or a sustained live forecast trial. Those checks
belong to the explicit milestone 9 release/pilot gate. The next implementation
step is conservative dynamic-location selection (milestone 8), with separate
products and invalidation on movement before adding Home/person/tracker entities.
