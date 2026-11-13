# First HA increment: temperature with honest age

Milestone 4, November 13, 2026. Decisions made under the user's delegated
accuracy/retention preferences. This is the original design and offline study.
[Milestone 5](TEMPERATURE_PILOT.md) implements the temperature pilot and records
its deviations, including a two-minute future-time tolerance. Production is unchanged.

## Scope and source decision

Adopt official processed `/observations/aws/10min/latest` for the first measured
temperature. Demonstrate **1474 Urridaholt** first; use 1470, 31475 and 3470 as
additional replay cases. This is not a claim of support for every AWS station.
No alternate endpoint, nearby station, forecast value or interpolation fills a
missing temperature. Other fields, dynamic locations and forecasts remain later
increments. Gottvedur is still a forecast candidate, not an observation fallback.

Longer term, retain separate observation sensors and an explicitly identified
forecast product. Do not construct an apparent observed condition from forecast
icons just to populate `weather.*`. The exact forecast-entity presentation waits
for its field/time contract; this increment does not remove any production feature.

## What the first station device contains

```text
Garðabær Urriðaholt (1474)
  Temperature                  5.2 °C
  Temperature observation time 13:00 UTC  [relative time display where supported]
  Temperature data status      Current / Retained / Missing / Stale / Error / Waiting
```

Temperature is an enabled normal sensor, not a diagnostic. The timestamp and
enum status are enabled diagnostic sensors so age/health are discoverable without
templates. Names are translated; IDs derive from station/product/field, not names
or measurement timestamps. Keep the prototype isolated from legacy entries;
existing production IDs and migration are a later release decision.

| Field | Source/meaning | HA contract for this increment |
| --- | --- | --- |
| Temperature | Official `t`, documented one-minute mean; preserve numeric precision | `SensorDeviceClass.TEMPERATURE`, native and suggested Celsius, display precision 1; user unit override wins. Zero and negatives are values. |
| Observation time | `time` belonging to the accepted temperature, interpreted UTC | `SensorDeviceClass.TIMESTAMP`, aware UTC datetime, no unit/state class. Remains visible when that temperature expires. No timestamp before a value is accepted or after that value is withdrawn. |
| Data status | Integration's interpretation, not an IMO measurement | `SensorDeviceClass.ENUM`, no unit/state class, translated options above. Remains available during source failures. |

**Statistics decision:** temperature has no `state_class` in the first pilot.
Normal recorder history is useful, but is a history of the HA display at receipt
time, not an archive backdated to observation times. Do not yet enable long-term
measurement statistics: first verify the effect of delayed/retained values and
unit overrides in the HA demonstration. This is a deliberate feature deferral,
not a claim temperature is an invalid measurement class. HA's [sensor contract][sensor]
defines native units, display conversion, timestamp/enum types and statistics.

Temperature attributes: `station_id`, `observation_time`, `expires_at`,
`data_status`, `source_product`, and attribution. Keep raw timestamp and response
provenance in diagnostics. Device info identifies the station by name/number;
static diagnostic attributes carry catalogue owner, coordinates and elevation.
Do not invent unsupported DeviceInfo properties or equate owner with instrument
manufacturer. Do not suggest/create a Home Assistant Area from a station name.

The status sensor carries `latest_result`, `last_attempt`, and
`last_successful_response` (clearly labelled API response, **not measurement**).
Do not put a ticking age counter or changing fetch timestamps on temperature.
The timestamp entity provides age without rewriting temperature every minute.
Standard/custom cards can ignore these diagnostics: a bare numeric badge cannot
be forced to display a retention warning. The pilot view must show all three.

## Freshness and retention decision

For the first ten-minute station pilot:

```text
measurement age < 20 minutes AND latest result supplies that valid sample
    -> CURRENT, numeric
measurement age < 30 minutes AND sample is still usable
    -> RETAINED, numeric + original measurement time
measurement age >= 30 minutes
    -> STALE, unavailable (never 0)
```

A failed request, missing newer field, omitted station, invalid candidate or
older response immediately makes a cached value **retained**, even below 20
minutes. A repeated valid response can clear the fetch/missing concern, but
cannot clear the age limit. At exactly 20 minutes the sample is retained; at
exactly 30 it is unavailable. The deadlines start at **measurement time**, not
first receipt, first error or most recent successful fetch.

These are engineering limits, not IMO guarantees. Ten-minute reporting plus
observed publication delays motivates a 20-minute current window; another ten
minutes allows bounded continuity. The [source study](SOURCE_STRATEGY.md) and
replay below support testing this at 1474. They explicitly do **not** justify
imposing this limit on regularly slower stations, or allowing everyone 90 minutes.
Later cadence classes need independent validation; never infer a relaxed limit
from an outage. Keep thresholds internal for the pilot, not user-tunable sliders.

Illustrative timeline, not an archived API response:

| Situation | Temperature state | Status / important distinction |
| --- | --- | --- |
| `t=5.2`, `time=13:00`, received 13:03 | 5.2 | Current; observation 13:00, expiry 13:30 |
| Timeout at 13:08 | 5.2 | Retained; still observation 13:00, expiry 13:30 |
| Newer 13:10 row has `t=null` at 13:13 | 5.2 | Retained; do not assign 13:10 to the old temperature |
| Nothing new at 13:30, even if request hangs | unavailable | Stale; independent timer, not waiting for next poll |
| Successful response, null/absent temperature, no previously accepted sample | unknown | Missing; successful communication without a known value |
| Failed/invalid response, no prior sample | unavailable | Error, with specific reason |
| Before any check | unavailable | Waiting; no restored numeric value |

Use HA `available=False` for unavailable states; `available=True` and
`native_value=None` for missing/unknown. This follows the distinction in HA's
[availability guidance][availability]. Brief, labelled retention during failure
intentionally departs from Core's immediate-unavailability guidance to honour the
user's chosen retention policy. Do not claim Core Silver-rule compliance for it.

### Revisions and invalid input

- Newer valid samples replace older samples; same-time numeric revisions update
  the number but retain the original deadline. Null-to-numeric at unchanged time
  must recover, as captured for 3470.
- **Explicit null at the cached sample's own timestamp withdraws that sample.**
  Return unknown immediately; do not resurrect an even older value. This
  conservative rule differs from retaining through a *newer* missing reading.
- Reject older rows after a newer valid record time has been seen, even when
  that newer row lacks temperature. Do not let cache regressions hide a gap.
- Reject JSON numeric strings, booleans, nonfinite numbers and temperature below
  absolute zero. Do not round/clamp into validity or invent local-climate limits.
  Finite plausible-type values are not certified instrument accuracy; data is
  preliminary. Broader quality checks require further field evidence.
- Require a full parseable observation datetime; interpret offset-free `time`
  as UTC under the [recorded provider convention](SOURCE_STRATEGY.md#timezone-evidence-and-remaining-contract-questions).
  The original sketch rejected future observation times; milestone 5 instead
  allows up to two minutes of explicitly flagged skew without extra lifetime.
  Reject missing/invalid times and duplicate station rows. Do not infer source
  time from fetch time or use hourly future-labelled records in this product.
- Do not restore observation values across restart/reload in this first pilot.
  Start empty and fetch. Station identity/metadata may persist; weather values
  do not. Changing a station must not inherit the old station's sample.

## Fetching, cache and expiry mechanics

| Concern | Decision for the next implementation |
| --- | --- |
| Normal polling | One shared asynchronous request every five minutes, with 0-30 s nonnegative jitter. Fetch immediately on initial setup; no exact publication-second assumption. |
| Sharing | One coordinator for the prototype entry; all three entities share its response. Never fetch in entity properties. Deduplicate station IDs before future batching; do not fetch once per entity. |
| Overlap/manual refresh | Single in-flight request; coalesce triggers. Respect the next-allowed-fetch deadline, including manual refreshes. No retry burst inside a poll. |
| Timeout/body | 20 s total timeout, bounded response size (initially 2 MiB), validated JSON structure and station identity. |
| Errors | Successive transport/HTTP/server/schema failures retry after 5, 10, then 15 minutes (cap), plus jitter. Valid `Retry-After` takes precedence when longer, including on 429/503. Invalid hints use bounded local backoff. |
| Missing data | Valid empty list, omitted station or null temperature is not a global server failure and does not escalate endpoint backoff. A well-formed response resets endpoint failures, not measurement age. |
| Metadata | Fetch/cache independently; reuse identity metadata within 24 hours. Metadata failure must not erase otherwise valid temperatures. Initial configuration needs validated station identity; never cache arbitrary API errors as metadata. |
| Weather cache | In-memory accepted sample and its original timestamp, plus latest outcome. No history stitching, source substitution, interpolation or indefinite stale-on-error. |
| Expiry | Schedule state transitions at observation +20/+30 min independently of polling/backoff. Also recompute on each response. Cancel/reschedule timers on replacement, withdrawal and unload. |
| Clock correction | Use monotonic remaining-lifetime deadlines as well as UTC age; a backward wall-clock adjustment or repeated body cannot extend an already established deadline. A forward jump can expire immediately. Test this in HA. |

These retry numbers balance recovery and load; the capture has too few failures
to prove they are optimal. Honour provider throttling, including after integration
reload in the same HA process. A full restart must not create an immediate loop
of retries; confirm startup/retry behaviour in the isolated pilot. No production
polling change is made here.

HA [2026.11.0 coordinator source][coordinator] was inspected: default entity
availability follows fetch success, and repeated failures need not notify
listeners again. Therefore the implementation must separate fetch health from
sample validity and use an independent expiry timer. Do not pretend a failed
fetch succeeded merely to keep an entity available. Override availability for
the bounded cached measurement; expose failures on the status sensor. Use the
public coordinator facilities, not patched internals. HA's [fetching guide][fetching]
also describes initial-refresh and retry handling. After validated station setup,
an initial weather failure should leave diagnostic entities visible with no
numeric temperature, not falsely restore one.

## Offline validation and consequences

The [executable policy sketch](temperature_policy.py) is research code only.
The [replayer](replay_temperature_policy.py) verifies archived response bodies and
evaluates each official poll in receipt order, with no field/source filling.
[Results](temperature-policy-replay.json), all **3,022 attempts per station**:

| Station | Current | Retained | Stale |
| --- | ---: | ---: | ---: |
| 1470 Reykjavik AWS | 3021 | 1 | 0 |
| 1474 Urridaholt | 2993 | 7 | 22 |
| 31475 Kauptun | 3015 | 6 | 1 |
| 3470 Akureyri police | 2812 | 178 | 32 |
| 2862 Hornbjargsviti | 1501 | 1001 | 520 |
| 6975 Sandbudir | 802 | 505 | 1715 |
| 2693 Gjogur | 264 | 12 | 2746 |

At 3470, 177 retained cases were newer null temperatures and one a transport
failure. Those are not 178 fresh measurements. At 6975, this policy would reject
much of a regularly slower series: keep it outside the pilot instead of silently
loosening everybody's expiry. At 2693, the many stale states correctly avoid
presenting long-obsolete weather as recent.

These are **poll-time counts**, not uptime or a replay of the new retry schedule.
They use the collector's actual request times and do not interpolate its gaps.
An expired sample remains labelled stale until replaced or withdrawn, even if a
newer row is null; `latest_result` records that separate missing-field outcome.
Synthetic tests additionally exercise the 20/30-minute boundaries without any
fetch, null revisions, invalid inputs, out-of-order records, restart and clock
rollback. The sketch requires a nondecreasing clock; production clock handling
and timers are still unimplemented. It accepts normalized timestamps from the
research parser, not a complete production HTTP/schema adapter.

Reproduce using the existing fixed snapshot:

```sh
python3 -m research.replay_temperature_policy \
  --snapshot ../vedur-api-research/analysis/2026-11-12-review/snapshot.sqlite3 \
  --archive ../vedur-api-research/data \
  --output research/temperature-policy-replay.json
python3 -m unittest tests.test_temperature_policy -v
```

## Next: isolated end-to-end demonstration

Milestone 5 should implement this slice on a pinned HA 2026.11.x Podman instance,
with a separate config/port and no production mount. Preserve the safeguard
against loading old production entries. Verify real JSON -> parser -> HA state,
unit override/precision, source timestamp, unknown versus unavailable, retained
status, expiry while requests hang/back off, Retry-After, startup failure,
reload/restart, timer cancellation and stable registry identity. Controlled
failures must use fixtures/test transport, not deliberate stress on IMO.

The milestone-4 tests do not establish HA compatibility, recorder behaviour,
browser presentation or production readiness. No push, release or deployment is
authorized by completing this design. Continue with the small demo; no further
routine policy approval is needed.

Checks completed: 108 tests run, 106 passed and two HA-dependent scaffold tests
skipped. The three new Python files pass Ruff. The archived replay regenerates
identically; 17 new tests exercise the policy and replay. No live weather requests
or changes to the collector were needed. Source data is from IMO; this design and
its interpretation are independent and unofficial.

[sensor]: https://contributors.home-assistant.io/core/entities/sensor/
[availability]: https://contributors.home-assistant.io/core/quality-scale/entity-unavailable/
[coordinator]: https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/helpers/update_coordinator.py#L649
[fetching]: https://contributors.home-assistant.io/core/integrations/fetching-data/
