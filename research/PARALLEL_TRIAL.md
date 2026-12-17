# Side-by-Side Production Comparison

## December 12 to 17: RC7 Review

**Window: Dec 12, 20:42 to Dec 17, 20:00 UTC.** Legacy `0.1.12` and parallel `0.2.0rc7` stayed loaded. Read 219,378 Recorder events across 263 enabled weather, alert and diagnostic series. The independent collector stayed active. Compare amounts only where station, source timestamp and period line up.

| Product | Live result |
| --- | --- |
| Observations | All **13,649** same-station, same-time fields shared between legacy and RC7 agreed. Of **42,371** distinct RC7 numeric readings, **32,687** matched the collector, **9,682** were unsampled, and two Akureyri readings differed by one percentage point of humidity. The archive cannot establish the revisions served to HA. |
| Rain | **597 of 629** distinct RC7 amounts matched both archive detail and the website hourly table; 32 were on routes outside the archive. All **176** shared legacy/RC7 one-hour amounts agreed. Kauptún, Reykjanesviti and Hallormsstaðaháls stayed unavailable instead of repeating RC6's unverified dry hours. Gjögur published one verified hour; Sandbúðir none. |
| Temperature availability | Both Home weather entities had temperature throughout the observed window. At fixed stations RC7 lost **39.8 h** at Gjögur, **14.4 h** at Sandbúðir, **14.0 h** at Bakkagerði and **13.1 h** at Hallormsstaðaháls out of 119.3 h. Gjögur and Hallormsstaðaháls gaps were stale readings, consistent with archive replay. |
| Forecasts | One current service snapshot, not historical forecast arrays: 16 RC7 entities returned data; **13** with archive coverage matched all **1,261** points. Four observation-only locations supplied no forecast. Fixed Urriðaholt and Kauptún agreed with legacy on temperature, condition and wind at all 97 shared forecast times. |
| Alerts | Both versions showed the same two real warnings and their update. RC7 switched phases at 18:00, 20:00, 21:00 and 23:00 UTC on Dec 13; legacy combined upcoming and active alerts and removed the expired warnings roughly 14 minutes later. During two failed checks RC7 marked the feed unavailable, then recovered. Person-following alerts were not configured. |

**Release decision:** keep RC7 opt-in. Replay the reporting-interval changes before changing retention, and keep whole-hour rain sources separate. On Dec 16 at 04:00 UTC, unconfigured Lónakvísl (6459) had **175.8 mm** in website detail and table, but **0 mm** in the official hour and all six official ten-minute replies (archive requests `547952`, `547686`, `547723`). Neither source is independent ground truth; this was not a production HA rain value.

## December 4 to 11 Station Comparison

**Window: Dec 4, 20:33 → Dec 11, 20:33 UTC.** Compare the separate rewrite install with the legacy install and raw collector. No changes to legacy, CAP setup, or dashboards.

| Coverage | Stations |
| --- | --- |
| Capital-area references | Urriðaholt (1474), Kauptún (31475) |
| Coastal and inland | Krossanesbraut (3471), Bakkagerði (4380), Gjögur (2693), Laufbali (6472) |
| Slower or missing products | Sandbúðir (6975), Blönduvirkjun (3229) |
| Varied operators and siting | Hallormsstaðaháls (5960), Reykjanesviti (31640) |
| Staffed report | Stykkishólmur (178) |

| Product | Compare by | Don't count as a wrong number |
| --- | --- | --- |
| Measurements | Station + field + original observation time | Collector first saw it later; expected expiry |
| Rain | Instrument + completed hour + six underlying values | Incomplete detail window; valid zero is a match |
| Forecast | Same station and a whole chart revision, keyed by valid time | Collector missed a revision; differing poll times |
| Alerts | CAP identity + active/upcoming phase at check time | Different phase-counting rules |

- **Dec 5, 08:38:59 UTC:** Verified rc6 after restart. Compare the previous snapshots against the hourly prefix; after rollout compare all times. Ten configured forecast stations returned 99 points each in the first rc6 snapshot.
- Recorder keeps 30 days. The workstation reads cached forecast arrays every six hours while up. The raw collector runs separately; neither HA Recorder nor forecast snapshots replace it.
- Local reports: `data/parallel-trial/soak-20261204/`. Exclude restart and cadence warm-up when attributing provider gaps.

| Dec 4–11 review | Result |
| --- | --- |
| Observations | **44,607/44,609** distinct readings matched; two Sandbúðir wind readings were not independently verified. All **13,016** comparable legacy readings agreed. |
| Rain | **733** hours matched the website table. **447** zeros without gauge evidence are withheld in RC7. One Gjögur zero had gauge evidence but a blank table amount; the true total is unconfirmed. |
| Forecasts | **6,618** points in eight snapshots across ten stations matched whole collector responses. Snapshots ended Dec 6 at 01:15 UTC; the later part of the week was not sampled in HA. |
| Alerts | **1,686** successful HA checks with no warnings. This validates an empty feed, not notification delivery. |
| Availability | Gjögur and Hallormsstaðaháls temperatures were unavailable for about **96 h** and **18 h**, mostly due to expiry. Replay the variable cadence before widening retention. |

## November Trial

| Product | Interim result, Nov 28 |
| --- | --- |
| AWS | All 6,343 numeric rewrite states matched the archive; 3,544 matched a later poll. All 3,736 shared legacy states agreed. |
| Rain | All 181 matched complete windows. Four Bakkagerði gaps lacked six readings; expiry was within 0.2 s of threshold. |
| Forecast | 146/147 snapshots matched whole charts, covering 10,007 points. All 204 overlapping temperatures, wind speeds, and icons agreed at the spot check. |
| CAP | 376 indices replayed. At the spot check, all five matched legacy identities; rewrite counted them as upcoming, not active. Not a live side-by-side CAP test. |

[Cached HA forecast snapshot reader](parallel_forecasts.py) · [Release gates](RELEASE_READINESS.md).
