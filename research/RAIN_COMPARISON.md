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

This was the initial evidence, not a permanent allowlist. The [current runtime](../custom_components/vedur_is/rain_coordinator.py) checks at :20, retries at :35, and retries at :50 when the hour is partial. A prior complete hour keeps its original timestamp and expires 90 minutes after its end. No zero-fill, rate conversion, or running total.

[Website table](https://www.vedur.is/en/vedur/athuganir/1/) · [Comparison script](rain_comparison.py) · [Current trial and Reykjavík route](PARALLEL_TRIAL.md).

## Airport Zeros (Issue 16)

Dec 9 check of the Nov 22 onward collector archive. Counts below use distinct source timestamps, not repeat polls.

| Evidence | Airport 1477 | Met Office 1470 |
| --- | --- | --- |
| Website observation map | 67 snapshots, all rain `null` (e.g. request 264) | Map uses route 1: 28 positive, 39 zero |
| Website latest / hourly detail | Not individually sampled | Latest: 124 positive, 275 zero, 1 null. Detail route 1 identifies instrument 1470; 260 positive ten-minute timestamps. |
| Official AWS ten-minute archive | Not individually sampled | 2,383 timestamps had numeric `r_raw`; corrected `r` was always null. |

**Same hour, direct comparison:** Dec 7 at 22:00 UTC, the [airport reply](https://www.vedur.is/api/observations/detailsByHour/?stationId=1477&hour=2026-12-07T22:00:00) held six rows with `precipitation: 0, accumulatedPrecipitation: null`. [Route 1](https://www.vedur.is/api/observations/detailsByHour/?stationId=1&hour=2026-12-07T22:00:00) also held six zeros, but each row identified 1470 and carried `accumulatedPrecipitation: 22.7`. The official AWS history that day had a raw gauge value in **0/144** airport rows and **144/144** Met Office rows.

Six zeros can mean different things. The next check is to test whether a numeric counter or another capability signal distinguishes genuine dry hours across stations. Do not use the counter as the hour's rainfall or change rain acceptance based on these two sites alone.
