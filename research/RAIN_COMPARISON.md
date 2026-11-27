# Website rain comparison

November 23, 2026. The [report](rain_comparison.py) compares exact station ID and
UTC hour-end across the website observation table, its detail endpoint, its
separate latest feed, and the documented AWS hourly `r`. No station aliases,
gauge-counter differences, or forecast amounts fill missing observations.

Run `python -m research.rain_comparison --snapshot SNAPSHOT --archive ARCHIVE
--output OUTPUT --since 2026-11-23T11:00:00Z` on a SQLite snapshot of the campaign.
The CSV has one row per station-hour; the JSONL has change events with archive
request IDs. A detail total requires six numeric readings from the **same reply**
with exact ten-minute endpoints. The first website amount is compared only with
detail already received; later comparisons are labelled separately. First seen
means first sampled, not official publication time. Off-the-hour rows are not
treated as closed hours, and a numeric row labelled in the future is not ready.

## First run

Snapshot cutoff **November 23, 12:36 UTC**, after roughly one hour of expanded
collection. Full local outputs: `data/2026-11-23-parallel-review/`.

| Check | Result |
| --- | --- |
| Website table | 17 hours with numeric amounts, four wet; no numeric revisions recorded in this short sample |
| Six-reading detail | 47 hours with numeric amounts, eight wet |
| First table amount versus detail | Seven matched at receipt; ten lacked complete detail then, five of which matched later; no observed mismatch |
| Official hourly `r` | No numeric amount for the reviewed hours; no valid amount comparison |

The first numeric table values were all *sampled* roughly 32–34 minutes after
the hour ended, not proof of when they arrived upstream. Keep observed rain
deferred. Next compare first values, later revisions and receipt-time matches by
station and checkpoint over several distinct wet events; establish waiting time
and expiry from that evidence, not from this first slice.

## Evening check

For the November 23 12:00-19:44 UTC slice, the table gave 136 numeric
station-hour values. Of those, 94 matched complete detail already available at
receipt, and 42 could not be verified at receipt. None of the comparable
values differed. No numeric revisions or official hourly amounts were
captured in this slice. The station set and sampling time affect these counts;
they do not prove finality or justify enabling observed rain.

## November 27 station admission

Through 08:49 UTC the post-launch archive supports a narrower product:
one completed hourly amount, calculated only from a single complete
`www.vedur.is/api/observations/detailsByHour/` response for the same station and
end time. Six readings at start + 10 minutes through end are required, including
explicit numeric zeros for a dry hour. Cross-check the website hourly table in
research; it is not a second runtime dependency. Official `r` is still absent
from the numeric observations sampled here. Forecasts, raw gauge counters,
partial hours and other stations supply no fallback.

| Station | Exact detail-to-table matches | Wet matches |
| --- | ---: | ---: |
| Garðabær Urriðaholt (1474) | 71 | 39 |
| Akureyri - Krossanesbraut (3471) | 92 | 7 |
| Bakkagerði (4380) | 79 | 61 |

These are distinct station-hours with both products captured, not all hours.
No match differed and no numeric detail revisions were captured. The runtime
parser additionally replayed 1,764 archived HTTP 200 detail responses for
these three stations: 821 complete batches matched the research calculation
and 943 incomplete/absent replies produced no amount. Other admitted AWS
stations either lacked comparable detail or had zero-only detail with no
matched wet hour. Reykjavik website station 1 is not substituted for AWS 1470.

The first scheduled request runs 20 minutes after the hour closes, after most
captured complete details first appeared. Retry once around minute 35 if
needed, with normal backoff and `Retry-After` taking precedence. On startup
before minute 20, ask for the most recent eligible hour. No repeated requests
after a valid amount during the same hour, and no historical backfill; an
upstream correction made after acceptance may not be seen. The previous
amount can be retained temporarily with its original interval, but expires
90 minutes after its own hour ended, even without another network result.
An entry reload can reuse the same bounded sample; a HA restart fetches anew.
The sensor has no cumulative statistics state class.

[Captured fixtures](../tests/fixtures/hourly-precipitation.json) retain source
request IDs and hashes. Wet example: request 64229 for 1474 includes
0.2 + 0.1 + 0.1 + 0.2 + 0.2 + 0.3 = 1.1 mm. Request 61654 had only three
rows and produced no amount. Request 69172 had six zeros and produced 0 mm.
An isolated HA 2026.11.0 live setup on November 27 read 0.7, 0.0 and 0.3 mm,
respectively, for 07:00-08:00 UTC, agreeing with the provider's 08:00 row
at [Urriðaholt](https://www.vedur.is/en/vedur/athuganir/1474/). No
production deployment or collector changes.
