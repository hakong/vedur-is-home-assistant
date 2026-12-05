# Observation Coverage: 36 Stations

**Choose nearby stations by usable measurements, not by a single reported interval.** This November archive used 3,022 polls. Field presence is evidence for that sample, not a guarantee.

| Class | Example | Why it matters |
| --- | --- | --- |
| Regular ten-minute | 27 stations had a ten-minute median step | First appearance can be late; a median hides gaps |
| Slower | 2862 Hornbjargsviti: 666 × 30 min; 6975 Sandbúðir: 336 × 60 min | A 30-minute expiry alone can discard normal readings |
| Bursts and gaps | 26400 Markalækur had 11 gaps of 21–24 hr; 2693 Gjögur had a gap of 4,270 min | An outage is not a slower reporting schedule |
| Sparse rows | 4380 Bakkagerði and 5316 Kvísker: temperature only among eight fields | Keep useful values; don't borrow the missing ones |
| No AWS ten-minute data seen | 1, 178, 293, 931, 31109, 51350, 51351 | This says nothing about staffed observations or forecasts |

## Revisions With Concrete Evidence

| Archive requests | Same source timestamp, different response | Required behavior |
| --- | --- | --- |
| 1202 → 1242, station 3470 | `t=null → 10.1`, wind `5.92` unchanged | Accept a late field |
| 194278 → 194324, station 6975 | `f=0 → null`, `fg=0 → null`, `p=null → 1014.13` | Withdraw invalidated fields; keep unrelated ones |
| 195808 → 195854, station 6430 | `d=42 → 43`, speed `4.77` unchanged | Accept correction without moving expiry |

The full sample had **654** null-to-value and **55** value-to-null transitions. AWS success and source progress are different things. See [runtime evidence](BASIC_OBSERVATIONS.md) and [location policy](LOCATION_POLICY.md).
