# Broader observation evidence

Milestones 2/6 reopened, November 17, 2026. **Core validation, not new station
admission.** Further UI work is deferred. Production is unchanged.

Follow-up: [four candidates passed individual-query and runtime admission checks](STATION_ADMISSION.md),
bringing runtime observation coverage to eight without changing expiry. The
study results below remain the original broader evidence, not blanket admission.

## Scope and result

The collector completed its planned campaign on November 15 at 22:58 UTC. A
consistent SQLite backup passes `quick_check`; the archive contains 256,268
requests. This study replays all **4,032 official ten-minute batch requests**,
November 1-15, for **36 stations and eight fields** through the actual parser and
measurement state: **1,161,216 field/poll evaluations**. Each consumed body is
hash/size verified. One request failed in transport; the other 4,031 were valid
responses, often incomplete for a requested station or field.

Every visible sample retained same-station/same-field numerical provenance and
respected the existing 20-minute current / 30-minute expiry policy. This is a
receipt-time model replay, not time-weighted availability or a simulation of HA's
scheduler. HTTP-to-HA tests separately check publication, units and expiry.

Artifacts: [all field statistics](observation-coverage.json),
[288-row CSV](observation-coverage.csv), [original-row excerpts](../tests/fixtures/observation-coverage.json),
[replay](observation_coverage.py), [replay regressions](../tests/test_observation_coverage.py).
The snapshot is local at `data/2026-11-16-core-review/index.sqlite3`; bodies remain
under `../vedur-api-research/data/`. No live API calls or collector changes.

## What matters for admission

| Class | Evidence | Decision |
| --- | --- | --- |
| Regular ten-minute reporting | 27 stations have a ten-minute median temperature step, but reliability and fields differ greatly | Review station/field gaps, not just the median; retain the current four-station runtime allowlist for now |
| Regular slower reporting | Hornbjargsviti: 666 thirty-minute steps, 3 sixty-minute steps; Sandbudir: 336 hourly steps | Separate policy decision needed; do not quietly label a 50-minute-old value current or slow polling for every station |
| Interrupted/burst reporting | Markalaekur: 520 ten-minute steps, but also 11 gaps of 21-24 hours; Gjogur: gaps up to 4,270 minutes | Not evidence for a daily cadence; do not learn a longer expiry from outages |
| Sparse fields | Bakkagerdi and Kvisker supply only temperature among these eight fields | Sparse does not mean unusable; never fill missing fields from another station |
| No readings in this product | 1, 178, 293, 931, 31109, 51350, 51351 | Keep out of this product's admission; this says nothing about their other API products |

Temperature first-value receipt lag p95 is roughly 4-9 minutes at the regularly
reporting stations. This includes our five-minute sampling delay, not just the
provider's publication delay. Receipt gaps have median 5.00 and maximum 9.34
minutes. These cannot explain the multi-hour source gaps above.

The table below describes this sample, **not permanent station capabilities**.
Fields means at least one parser/time-accepted value, not continuous availability.
Step is median temperature source step, not a promise of instrument frequency.
Stale is the count of temperature poll evaluations exceeding the pilot policy;
zero can also mean entirely missing (first rows), not perfect availability.

T=temperature, RH=humidity, Td=dew point, F=wind speed, Fg=gust, D=bearing,
P=sea-level pressure, Ps=station pressure. Full per-field counts, source-step
histograms, ages, owners and quality flags are in the linked artifacts.

| Station | Fields seen | Step (min) | First-value lag p95 (min) | Stale temperature polls |
| --- | --- | ---: | ---: | ---: |
| 1 Reykjavik | None | - | - | 0 |
| 178 Stykkisholmur | None | - | - | 0 |
| 293 Litla-Avik | None | - | - | 0 |
| 931 Hjardarland | None | - | - | 0 |
| 1453 Gardskagaviti | T, RH, Td, F, Fg, D, P, Ps | 10 | 9.1 | 1 |
| 1470 Reykjavik | T, RH, Td, F, Fg, D, P, Ps | 10 | 4.1 | 0 |
| 1474 Gardabaer Urridaholt | T, RH, Td, F, Fg, D, P, Ps | 10 | 4.1 | 22 |
| 1679 Skardsheidi Midfitjaholl | T, RH, Td, F, Fg, D | 10 | 4.1 | 240 |
| 1868 Fiflholt a Myrum | T, RH, Td, F, Fg, D, P, Ps | 10 | 4.0 | 683 |
| 2631 Flateyri | T, RH, Td, F, Fg, D, P, Ps | 10 | 4.1 | 0 |
| 2693 Gjogur | T, RH, Td, P, Ps | 10 | 4.1 | 2746 |
| 2862 Hornbjargsviti | T, RH, Td, F, Fg, D, P, Ps | 30 | 9.1 | 688 |
| 3229 Blonduvirkjun | T, RH, Td, F, D, P, Ps | 10 | 9.1 | 0 |
| 3292 Svartarkot | T, RH, Td, F, Fg, D, P, Ps | 10 | 4.1 | 163 |
| 3470 Akureyri logreglustod | T, RH, Td, F, Fg, D, P, Ps | 10 | 8.5 | 37 |
| 3471 Akureyri - Krossanesbraut | T, RH, Td, F, Fg, D, P, Ps | 10 | 4.1 | 0 |
| 4271 Egilsstadaflugvollur | T, RH, Td, F, Fg, D, P, Ps | 10 | 4.1 | 0 |
| 4380 Bakkagerdi | T | 10 | 4.1 | 0 |
| 4921 Rif a Melrakkaslettu | T, RH, Td, F, Fg, D | 10 | 4.1 | 0 |
| 5316 Kvisker | T | 10 | 4.1 | 0 |
| 5960 Hallormsstadahals | T, RH, Td, F, Fg, D, P, Ps | 10 | 4.1 | 0 |
| 5993 Seley | T, RH, Td, F, Fg, D, P, Ps | 10 | 9.1 | 1 |
| 6222 Samsstadir | T, RH, Td, F, Fg, D | 10 | 4.1 | 0 |
| 6430 Burfell | T, RH, Td, F, Fg, D, P, Ps | 10 | 9.1 | 0 |
| 6459 Lonakvisl | T, RH, Td, F, Fg, D, P, Ps | 10 | 9.1 | 0 |
| 6472 Laufbali | T, F, Fg, D, P, Ps | 10 | 4.1 | 22 |
| 6975 Sandbudir | T, RH, Td, F, Fg, D, P, Ps | 60 | 9.1 | 2260 |
| 26400 Markalaekur | T, RH, Td, F, Fg, D, P, Ps | 10 | 9.1 | 2933 |
| 31109 Arnarnesvegur | None | - | - | 0 |
| 31392 Hellisheidi | T, RH, Td, F, Fg, D | 10 | 9.1 | 2 |
| 31475 Gardabaer - Kauptun | T, RH, Td, F, Fg, D | 10 | 9.1 | 1 |
| 31640 Reykjanesviti | T, RH, Td, F, Fg, D, P, Ps | 10 | 9.1 | 1 |
| 34326 Biskupshals | T, F, Fg, D | 10 | 9.1 | 1 |
| 35116 Borgarhofn | T, RH, Td, F, Fg, D | 10 | 9.1 | 4 |
| 51350 BIKF braut 10 | None | - | - | 0 |
| 51351 BIKF braut 19 | None | - | - | 0 |

## Revisions with concrete evidence

These are original values/timestamps, with full URLs and body hashes in the
fixture. The API calls are the collector's `parameters=all` batch, not fabricated
individual requests. Counts below are field transitions, not independent events.

| Case | Captured example | Expected HA behaviour |
| --- | --- | --- |
| Late fields: 654 null-to-value transitions | 3470, requests 1202 -> 1242: `time=2026-11-02T00:30:00`, `t=null -> 10.1`, `f=5.92` unchanged | Reparse same-time rows; keep the original source time and independent field state |
| Withdrawn values: 55 value-to-null transitions | 6975, requests 194278 -> 194324, received 14:04 -> 14:09 on Nov 12: `time=14:00`, `f=0 -> null`, `fg=0 -> null`; `p=null -> 1014.13` | Remove the withdrawn wind values, not report calm or retain the withdrawn zero; preserve temperature/station pressure and accept newly supplied sea-level pressure |
| Numeric revision | 6430, requests 195808 -> 195854: Nov 12 `time=16:00`, `d=42 -> 43`, `f=4.77` unchanged | Show 43 degrees without renewing the original 16:30 expiry |

The existing runtime model handles these cases; no production policy fix was
needed. Eight added tests cover receipt-order replay, missing/failure retention,
future/out-of-order rejection, withdrawal/recovery, accounting, original fixture
transitions and the two new HTTP-to-HA cases. HTTP tests remap only the station ID
to the existing 1474 harness; values, source/receipt times remain unchanged. The
model replay uses original station IDs. Future timestamps, malformed envelopes
and rollback are synthetic tests here: this selected processed-product replay did
not encounter them. Other products have different captured evidence.

Verification: **364 tests pass** in offline HA 2026.11.0, including eight added
regressions. Changed Python passes Ruff and formatting checks. Existing HA/research
resource warnings remain. No browser or new live API validation claimed.

## Next core work

1. Select a small geographical/provider expansion from the ten-minute candidates;
   verify individual `parameters=basic` and metadata against the batch contract
   before changing admission. Changing location candidates also needs movement,
   sharing and bounded-fallback tests. A full set of fields is not an admission rule.
2. Make the slower-station policy explicit before admitting 2862/6975. A measured
   schedule may justify a distinct labelled retention window, but cannot justify
   hiding age or adapting expiry upwards during an outage.
3. Revisit the forecast horizon with the final snapshot: preserve real 3/6-hour
   spacing rather than inventing hourly points. Then revisit observed rain only
   with evidence that closes the known interval/finalisation gaps.

This does not certify every endpoint or all combinations of failures. The
[quirk disposition table](API_QUIRKS.md#core-validation-disposition) separates
implemented protections, excluded products and remaining work. No UI work,
new station admission, expiry relaxation, source mixing or production changes.
