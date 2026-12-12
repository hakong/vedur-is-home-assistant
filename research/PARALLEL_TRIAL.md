# Side-by-Side Production Comparison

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
