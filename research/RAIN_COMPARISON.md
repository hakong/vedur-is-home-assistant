# Measured Rain: Website Table vs Detail

**A completed clock hour can be measured without using the ambiguous latest precipitation field.** Compare exact station identity and end time; sum only six valid ten-minute amounts.

| At station 1 (Reykjavík), Nov 23, 06:00 UTC | Amount |
| --- | --- |
| Website's hourly table | 6.3 mm |
| Detail rows from 05:10 to 06:00 | 0.3 + 1 + 1 + 1.3 + 1.4 + 1.3 = **6.3 mm** |
| Official hourly `r` in the reviewed sample | No numeric amounts |

## Evening Check

On the first scan only **7 of 17** table hours could be verified on receipt. Five more matched once the detail rows arrived. An incomplete response is not a disagreement; publishing a partial sum would be.

## November 27 Station Admission

| Station | Exact matches | Wet matches |
| --- | ---: | ---: |
| 1474 Urriðaholt | 71 | 39 |
| 3471 Krossanesbraut | 92 | 7 |
| 4380 Bakkagerði | 79 | 61 |

This was the initial evidence, not a permanent allowlist. Both runtime versions check at :20, retry at :35, and retry at :50 when the hour is partial. A prior complete hour keeps its original timestamp and expires 90 minutes after its end. No zero-fill, rate conversion, or running total.

[Website table](https://www.vedur.is/en/vedur/athuganir/1/) · [Comparison script](rain_comparison.py) · [Archived trial and Reykjavík route](https://github.com/hakong/vedur-is-home-assistant/blob/v0.2.1/research/PARALLEL_TRIAL.md).

## Airport Zeros (Issue 16)

Dec 9 check of the Nov 22 onward collector archive. Counts below use distinct source timestamps, not repeat polls.

| Evidence | Airport 1477 | Met Office 1470 |
| --- | --- | --- |
| Website observation map | 67 snapshots, all rain `null` (e.g. request 264) | Map uses route 1: 28 positive, 39 zero |
| Website latest / hourly detail | Not individually sampled | Latest: 124 positive, 275 zero, 1 null. Detail route 1 identifies instrument 1470; 260 positive ten-minute timestamps. |
| Official AWS ten-minute archive | Not individually sampled | 2,383 timestamps had numeric `r_raw`; corrected `r` was always null. |

**Same hour, direct comparison:** Dec 7 at 22:00 UTC, the [airport reply](https://www.vedur.is/api/observations/detailsByHour/?stationId=1477&hour=2026-12-07T22:00:00) held six rows with `precipitation: 0, accumulatedPrecipitation: null`. [Route 1](https://www.vedur.is/api/observations/detailsByHour/?stationId=1&hour=2026-12-07T22:00:00) also held six zeros, but each row identified 1470 and carried `accumulatedPrecipitation: 22.7`. The official AWS history that day had a raw gauge value in **0/144** airport rows and **144/144** Met Office rows.

## Gauge Evidence Across Stations

Replay through Dec 10, 13:43 UTC: **10,437 distinct hours across 29 instruments**, using the first six-row reply within 90 minutes of the hour ending. Match website detail by returned instrument ID and compare the same hour in the published table.

| Check | Result |
| --- | --- |
| Six zero amounts, no numeric website counter in any row | **5,530** hours. Of those, **4,756** had an explicit null in the captured website table. None matched a numeric table zero. |
| Preservation check | All **3,278** zero hours corroborated by the website table and all **1,628** positive detail hours had at least one numeric website counter. A counter value of zero counts as numeric. |
| Can official `r_raw` validate a website zero? | Not by itself. Lónakvísl (6459), Dec 9 at 08:00: official `r_raw: 845.0` was present in all six readings. Website detail had six zeros with no counters, and the table was null (requests 386171, 386257, 408985). |
| Does a numeric website counter prove the hour is dry? | No. Búrfell (6430), Dec 10 at 02:00 had six zeros and numeric counters while the captured table was null (404006, 414909). The table can withhold an amount even with counter evidence. |

**#16 fix:** For a complete-looking all-zero hour, require at least one finite, nonnegative `accumulatedPrecipitation` in that same detail reply; otherwise withhold the value and report `zero_without_gauge_counter` in diagnostics. Keep summing only the `precipitation` amounts. This rejects the observed placeholder pattern, not every possible gauge fault. Official `r_raw` is not a runtime requirement or a source of amounts.

## Official Hourly Rain Follow-Up

Dec 11 check: the documented [AWS hourly endpoint](https://api.vedur.is/weather/openapi.json) now returned usable amounts in both history and recent live captures. This was not true throughout the earlier live archive.

| Evidence | Result |
| --- | --- |
| Dec 7–9 history, the nine stations in [the issue follow-up](https://github.com/hakong/vedur-is-home-assistant/issues/16#issuecomment-7555542330) | All **648** hourly `r` values had six measurements and matched the six official ten-minute amounts; **34** hours were wet. Airport 1477 still had null hourly rain in all 72 control hours. |
| Live archive at Gjögur 2693 and Sandbúðir 6975 | First numeric complete hours appeared on Dec 11. All **13** observed complete totals were first seen **8–19 minutes after hour end**, with no change while that complete hour was still returned by `latest`. There are gaps; this is not continuous coverage. |
| Fast-reporting controls 1470 and 1474 | A future-labelled hour could carry a numeric amount with only one measurement; an incomplete numeric amount also appeared after the hour ended. Require both the exact ended hour and count six. |
| Gjögur, Dec 11 at 22:00 UTC | Official total **0.2 mm**, count six. Its 21:10 row was 0.2 mm. The website omitted 21:10 and said 0.1 mm at 21:30, when the official row said zero. Combining the feeds would yield 0.3 mm. |

**Early proposal:** try official `r` for complete, exact hours, using history if `latest` has advanced. Subsequent source decision below; no website fallback.

## Receipt-Time Replay: December 11–14

[Replay script](replay_official_hourly_rain.py) · 35 station IDs queried by both jobs · 2,800 station-hours · cutoff Dec 14, 08:00 UTC. Each check sees only replies captured by that time. An official value must be for the exact ended hour, have `count_measurements: 6`, and contain numeric, nonnegative `r`. The retained-capture case models a five-minute collector, not a history request or the current HA implementation.

| Cutoff | Website (RC7 rules) | Official `latest` alone | Official complete hour seen by then | Website gaps covered by retaining the official hour |
| --- | ---: | ---: | ---: | ---: |
| :20 | 838 | 343 | 1,035 | 350, including 62 wet hours |
| :35 | 864 | 120 | 1,035 | 327 |
| :50 | 864 | 115 | 1,035 | 327 |

- **Slow stations:** by :20, official data supplied 44 of 80 hours at Gjögur (website: one) and 67 of 80 at Sandbúðir (website: zero). The first complete replies were seen 8–19 minutes after hour end. These were the only two of the report's nine stations in both archive jobs. The earlier Dec 4–10 replay found no complete numeric official totals.
- **Same hour, different amounts:** 124 of 708 hours available from both sources at :50 disagreed by at least 0.1 mm. At Lónakvísl (6459), Dec 12 at 23:00 UTC, official `r` and all six official ten-minute values were **0 mm**; website detail summed to **24.7 mm** (requests `472337` and `472454`). The archive does not adjudicate which is right. Overall, 882 of 888 official totals with all six official ten-minute amounts captured on time agreed within rounding.
- **Subtracting website counters:** matched the website's own amount in all 860 comparable hours, but differed from official `r` in 193 of 866 comparisons, and counters went backwards 40 times. Matching the website is not independent validation or evidence that subtraction safely fills a missing hour.

## Source Decision After RC7

- IMO confirmed that external clients should use `api.vedur.is` for observations. Use one official UTC-day history request per station instead of the website or official `hour/latest`. Verified that `00:00` belongs to the day in `time`, even when `hour` says `24`.
- The Dec 16 live check reproduced Lónakvísl's official `0 mm` with six measurements and Reykjavík airport's `null` with six. Neither becomes a website fallback. See the [HTTP-to-HA fixture](../tests/fixtures/official-hourly-rain.json) and [RC7 comparison](https://github.com/hakong/vedur-is-home-assistant/blob/v0.2.1/research/PARALLEL_TRIAL.md#december-12-to-17-rc7-review).
- Keep the richer website forecasts. RC7 itself has not changed; compare coverage in HA again before a stable release.
