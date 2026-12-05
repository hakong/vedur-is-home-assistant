# Measured Rain: Full Pre-Launch Campaign

| Check | Result | Lesson |
| --- | --- | --- |
| AWS corrected `r` | Null in 114,870 ten-minute and 114,867 hourly rows | Missing is not zero. |
| AWS `r_raw` | 62,472 numeric rows, 1,613 decreases | Do not convert counter changes into rainfall without a contract. |
| Latest vs six detail readings | 335 exact matches on receipt: 198 distinct ends, 80 wet | Use receipt order, not a retrospective join. |
| Same comparison after all data arrived | 1,016 matching polls; 681 only complete later | Hindsight overstates live coverage. |
| Revisions and failures | 39 same-time latest revisions; 6,790 HTTP 200 error envelopes | Neither matching timestamps nor HTTP 200 guarantees valid unchanged data. |

## Concrete Responses

| Archived request | Payload change | Why it matters |
| --- | --- | --- |
| `/api/observations/latest/?stationId=1470`, 211 → 300 | Same Nov 1 23:00 time, `precipitation: null → 0.1` | Late values exist. |
| Same route, station 1474, 238051 | Nov 14 20:10: `precipitation: 0`, almost 179 minutes old on receipt | Real zero does not mean it's dry now. |
| AWS ten-minute `parameters=all`, 4380, 245328 → 245376 | `r: null` both times, `r_raw: 54692.52 → 625.53` | A falling counter is not a validated reset or rain amount. |

[Exact excerpts and provenance](../tests/fixtures/observed-precipitation-final.json). This study deferred live exposure; [post-launch evidence](RAIN_COMPARISON.md) later supported using completed website detail windows instead.
