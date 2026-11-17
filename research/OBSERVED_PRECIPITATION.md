# Observed precipitation decision

Milestone 7C2, November 15, 2026. **Defer observed rain from the bounded pilot.**
Forecast amounts have a separate [contract](FORECAST_PRECIPITATION.md). Neither
forecast rain nor an accumulation counter may fill a missing measured amount.

The [final-campaign follow-up](OBSERVED_PRECIPITATION_FINAL.md) extends this
historical snapshot and retains the deferral. Counts below describe November 1-12.

## What the archive establishes

The [receipt-ordered study](observed-precipitation-inventory.json) replays 39,924
relevant requests from the November 1-12 snapshot. Detail/latest comparisons cover
the collector's eight detail stations. Every raw body is hash/size checked.
These are poll counts, including repetitions, not independent rain events.

| Check | Result | Consequence |
| --- | --- | --- |
| Official ten-minute `r` | No numeric value in 85,982 rows | Its documented ten-minute amount contract is useful, but does not provide working coverage in this sample. |
| Official ten-minute `r_raw` | 46,713 numeric rows | Not interchangeable with `r`; do not expose the raw accumulation counter as an amount or rate. |
| Official hourly `r` | No numeric value in 85,975 rows | Changing to hourly does not solve this sample's missing rain. |
| Six exact detail timestamps already received when latest arrived | 133 matching poll comparisons, at 1474, 6472 and 2693 | Supports preceding-hour interpretation only where a complete window is actually available. |
| Same comparisons using the final archived details | 341 matching comparisons; 208 only complete later | A retrospective join exaggerates real-time completeness. It cannot validate filling missing live readings. |
| Error envelopes inside HTTP 200 | 5,080 relevant requests | Transport success cannot be treated as a successful data check. |

At 1474, 52 comparisons were complete at receipt, versus 109 retrospectively.
At 6472, these counts were 39 versus 75; at 2693, 42 versus 157. At the other five
detail stations this sampling produced no complete comparisons. This does **not**
prove those upstream stations lack complete data: the collector queried completed
hours early and often missed their later final readings.

Concrete [captured example](../tests/fixtures/observed-precipitation-evidence.json):
request 13574, `/api/observations/latest/?stationId=1474`, received November 2 at
18:13:48 UTC, has a matching wet six-reading window already present in the archive.
The fixture retains its full latest row and all six detail rows with independent
request IDs, URLs, receipt times and hashes. It also retains an incomplete wet
window so tests cannot silently replace a missing detail with zero.

Latest-row age is itself station-dependent: 1470's median was 38.8 minutes and
95th percentile 68.8 minutes; 1474's were 13.8 and 18.8. At 2693 the latest row
became days old. These are row timestamps, **not proven rain-publication times**.
A blanket longer expiry would conceal failures at one station to accommodate
another. Nothing here justifies carrying rain forward indefinitely.

## Deliberate exclusions and reopening criteria

- No observed rain sensor, intensity conversion, daily total or counter differencing
  yet. This avoids relabelling amounts as mm/h (issue #4), reset artefacts and
  false zeros. Other observations and forecasts remain useful independently.
- Do not fetch six samples and assume their presence proves full interval coverage
  or absence of later correction. The current study checks exact timestamps and
  values, not a guaranteed gauge measurement/quality contract.
- Reopen after a bounded wet-period study repeatedly fetches completed detail hours
  late enough to observe finalisation and revisions, with explicit negative/reset
  counter cases, per-field timestamps and missing-reading semantics. Provider
  confirmation of the latest amount's period/completeness would be stronger still.
- The original collector is unchanged. More identical early-hour polling is not
  the needed evidence. Do not expand calls or add a source to the integration
  simply to make the display complete.

Five regressions verify captured lineage, no retrospective look-ahead, counter
separation and missing/invalid versus zero. Reproduce with
`research.observed_precipitation_study` and its snapshot/archive/output arguments.
This explicitly deferred capability completes 7C2's decision, not observed-rain
implementation or a claim that the upstream APIs are universally broken.
