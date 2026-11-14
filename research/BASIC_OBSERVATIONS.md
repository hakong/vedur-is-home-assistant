# Milestone 6 complete: bounded basic-observation pilot

November 14, 2026. Eight observation fields at four reviewed stations. This
completes the bounded pilot, not a production release or national coverage.
Production and the collector are unchanged.

## Admitted scope

| Station | Provider | Why included / observed gaps |
| --- | --- | --- |
| 1474, Garðabær Urriðaholt | IMO | Existing baseline; calm/bearing conflicts and an outage |
| 31475, Garðabær - Kauptún | Vegagerðin | Pressure always null in this sample; humidity above 100% and missing dew point |
| 3470, Akureyri lögreglustöð | IMO | Late fields at unchanged timestamps; temperature/moisture/pressure can arrive separately from wind |
| 3229, Blönduvirkjun | Landsvirkjun | Third provider, higher elevation; gust always null in this sample |

All four have median observed source steps of ten minutes. Numeric poll-sampled
p95 ages are roughly 9 minutes (1474/3470) or 14 minutes (31475/3229), **not
publication guarantees**. Outages still expire. Field-specific evidence is in the
[moisture](moisture-inventory.csv), [wind](wind-inventory.csv) and
[pressure](pressure-inventory.csv) inventories. Official metadata request 106
supplies names/providers; metadata is validated again at setup, not populated
from our selector labels.

| Values | Default unit | Contract |
| --- | --- | --- |
| Temperature, humidity, dew point | C, %, C | [Independent field quality and age](MOISTURE_CONTRACT.md) |
| Mean wind, gust, bearing | m/s, m/s, degrees | [Documented periods and guarded direction](WIND_CONTRACT.md) |
| Sea-level and station-level pressure | hPa each | [Separate reference levels](PRESSURE_CONTRACT.md) |

Each station has eight value entities and sixteen diagnostic time/status entities,
enabled in this pilot. HA user unit overrides are respected; long-term statistics
remain disabled. Source field/product, station/provider, period where known,
quality and original time are visible. No other API, station or forecast fills
a missing measurement. Every field independently uses the 20/30-minute policy.

One station per entry; duplicates blocked; other entries survive removal/reload.
Existing 1474 identities are preserved. Every station's entities share one request
per five minutes plus jitter: at most four observation requests per five minutes
for all four stations, not 96 entity requests. Per-station gates survive reload
and removal/re-add. Metadata caching, 5/10/15-minute failure delays and Retry-After
handling remain. CAP is independent. Broader batching is deferred with coverage.

## Evidence and acceptance

- [Actual-parser/model replay](replay_basic_observations.py): all 3,022 archived
  polls, four stations, eight fields. [Results](basic-observations-replay.json)
  account for every field/poll and assert same-field numeric lineage and age limits.
  Receipt-time replay is not simulated HA timing or time-weighted uptime.
- 1474 temperature expires in 22 sampled polls; its bearing is rejected in 70.
  Kauptun has 30 humidity rejections. Its pressure and Blonduvirkjun gust stay
  missing throughout successful polls, never filled from another station.
- [HTTP-to-HA tests](../tests/test_temperature_runtime.py) replay selected original
  four-station rows **without remapping IDs**, alongside earlier focused remapped
  cases and synthetic faults. Coverage includes setup, missing/late fields,
  quality, expiry, revisions, units, restart/reload, duplicates, error isolation,
  removal/re-add and metadata retry. This is not every possible combination.
- 205 tests passed in pinned HA 2026.11.0 with external network disabled. Ruff
  passed for changed code. Existing wider research lint and SQLite/HA framework
  resource warnings remain outside this change.
- Desktop (1280px) and mobile-width (390px) browser checks found no dashboard
  configuration errors. A live restart exposed double-removal of HA's one-shot
  stop listener in both coordinators; fixed, with no-error shutdown assertions
  added to the real HA restart tests.
- Live isolated HA matched an independent official `parameters=basic` batch for
  all four Nov 14 16:10 records: 1474 wind 0.6/1.5 m/s, pressure 1008.53/1003.6 hPa;
  Kauptun pressure unknown; 3470 temperature -5.3 C; Blonduvirkjun gust unknown,
  station pressure 963 hPa. The CAP entry still loaded. This is an initial check,
  not sustained validation of the expanded pilot.

## Explicit deferrals

| Deferred | Reason / revisit criterion |
| --- | --- |
| Other stations, including 30/60-minute reporters | Establish per-field cadence and retention first; do not learn longer expiry from outages. |
| Visibility, cloud cover, manual stations | Coded values and other products need their own meaning/quality contracts. |
| Long-term statistics | Resolve receipt-time aggregation of retained values and angular statistics. |
| Dynamic/nearby locations | Milestone 8: selection, movement and fallback must preserve field contracts. |
| General UI, broad batching, migration and release | Milestone 9; current selector deliberately exposes only reviewed pilot stations. |

Next: milestone 7, investigate one forecast product's run/valid-time, interval and
condition contract before implementing forecast entities. Precipitation remains
a separate work package, not a reason to mix it into these observations.
