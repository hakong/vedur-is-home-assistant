# Observed precipitation: final campaign review

November 17, 2026. **Keep observed rain deferred.** This extends the
[earlier decision](OBSERVED_PRECIPITATION.md), not the integration's rain support.
Forecast amounts remain a separate product; no forecast or counter fills missing
measurements.

## Evidence and limits

The [receipt-ordered study](observed-precipitation-final.json) covers 53,384 requests
through November 15, 22:58 UTC. Original wire bodies pass hash/size verification.
Scope: official ten-minute/hourly batch observations and Gottvedur latest/details
at 1470, 1474, 2631, 1868, 6222, 6459, 6472 and 2693. This is not all stations.

| Check | Final result | Meaning |
| --- | --- | --- |
| Official corrected `r` | Explicit null in 114,870 ten-minute and 114,867 hourly rows | No measured amount available here; never replace with zero. |
| Ten-minute `r_raw` | 62,472 numeric rows; 1,613 decreases at advancing timestamps | Counter differences are not validated rainfall; decreases do not establish their cause. Hourly `r_raw` is absent, not explicit null. |
| Six exact details available when latest arrived | 335 matching polls; 198 distinct station/end times, 80 wet | Supports a preceding-hour amount in these cases; overlapping windows are not independent rain events. |
| Same comparison with final archived details | 1,016 matching polls, 681 complete only later | Hindsight overstates what a live client could know. |
| Same-time latest rain revisions | 39 | Repeated timestamp does not imply unchanged values. |
| HTTP 200 error envelopes | 6,790 requests; another four transport/capture failures | HTTP success alone does not establish usable data. |

| Station | Matching polls | Distinct end times | Wet end times | Maximum matching row age |
| --- | ---: | ---: | ---: | ---: |
| 1474 | 72 | 43 | 15 | 18.83 min |
| 6472 | 56 | 29 | 25 | 23.98 min |
| 2693 | 207 | 126 | 40 | 29.15 min |

The other five stations had no complete receipt-time comparisons in this sample.
All complete numeric comparisons matched within 0.000001 mm. This does not prove
universal interval coverage, finality or a safe expiry. Only 128 of 6,274 successful
detail responses contain six rows. Collection timing matters: current-hour queries
arrived before the requested end; previous-hour queries arrived a median 2.29
minutes after it (95th percentile 32.21). Missing delayed final readings is a
collection blind spot, not proof those readings never exist upstream.

## Concrete responses

[Unchanged captured rows and provenance](../tests/fixtures/observed-precipitation-final.json)
include request URLs, receipt times, IDs and original full-body hashes:

- GET `https://www.gottvedur.is/api/observations/latest/?stationId=1470`:
  request 211 received November 1 at 23:13:46 has
  `{"observationTime":"2026-11-01T23:00:00","precipitation":null}`;
  request 300 at 23:18:45 has the same time and `precipitation: 0.1`.
- GET `https://www.gottvedur.is/api/observations/latest/?stationId=1474`:
  request 238051 received November 14 at 23:08:47 has
  `{"observationTime":"2026-11-14T20:10:00","precipitation":0}`.
  The numeric zero is 178.79 minutes old, not evidence of current dry weather.
- Official `/weather/observations/aws/10min/latest?parameters=all` batch,
  station 4380: requests 245328/245376 contain
  `{"time":"2026-11-15T08:30:00","r":null,"r_raw":54692.52}` then
  `{"time":"2026-11-15T08:40:00","r":null,"r_raw":625.53}`.
  Do not label this a proven reset or manufacture rainfall by clamping the drop.
- Latest request 13574 at 1474 has `precipitation: 0.1`; the fixture retains all
  six matching detail rows already received before it. This is positive evidence,
  alongside the incomplete cases, rather than assuming the entire API is broken.

## Decision and tests

No observed amount/rate, counter differencing, daily totals or longer rain expiry
is added. Reopening needs bounded wet-period evidence with completed hours queried
again after delay, revisions/withdrawals retained, and reliable interval and
completeness semantics. More identical early polling will not resolve that gap.

Thirteen new tests check captured lineage and these distinctions. Synthetic audit
faults separately test late sixth readings, omitted-row withdrawal on replacement,
null corrections, repeated polls and corrupt archives. These are research tests,
not an end-to-end HA rain implementation. No live requests or production changes.
