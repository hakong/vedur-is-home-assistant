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
