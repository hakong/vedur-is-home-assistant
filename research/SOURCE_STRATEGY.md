# Why the Rewrite Uses Separate Sources

**Use one source per product, not one hostname for everything.** A measurement and a forecast can share a card, but one should never silently fill the other's missing values.

| Approach | What we learned |
| --- | --- |
| Official JSON only | Prompt, documented AWS readings at 29/36 sampled station IDs. Corrected rain was null; no surface forecast endpoint in the reviewed schema. |
| Website JSON only | Rich chart forecasts at 35/40 sampled sites. Observation temperature at 30/36; latest observations can be old and batch differs from individual. |
| XML only | Batchable and documented. Temperature at 30/36 IDs, generally older; forecast coverage 27/40, fewer fields, blended observation sources. |
| Separate products | **Chosen.** Official readings, website chart, completed website rain windows, official CAP. Keep product, station, time, and expiry visible. |
| Fill missing fields across feeds or stations | Rejected. Similar-looking values don't prove equivalent instruments, periods, or revisions. |

| Official AWS vs website latest at matched observation times | Pair count | Absolute difference, p95 / max |
| --- | ---: | --- |
| Temperature | 32,153 | 0.03 / 0.05 °C |
| Wind speed | 28,779 | 0.03 / 0.05 m/s |
| Gust | 28,817 | 1.83 / 16.5 m/s |
| Humidity | 25,636 | 0.5 / 5 percentage points |

Close temperatures don't establish equivalent gust or rain windows. Repeated numeric values don't establish freshness. At Urriðaholt the median first-seen temperature age was 3.46 minutes for AWS versus 13.80 minutes for website latest.

## Can Dynamic Locations Work Without Blending?

Yes. Example from catalogue geometry: near Borgarnes an observation station was **6.97 km** away and the virtual forecast site **0.45 km**. Offshore, the nearest candidates were **91.44 km** away; don't show them as local. [Current limits, fallbacks, and overrides](LOCATION_POLICY.md).

## Timezone Evidence and Remaining Contract Questions

- UTC is the working convention for offset-free timestamps. Equivalent naive, `Z`, and `+01:00` history bounds produced the same rows in the [timed probe](WEBSITE_LAUNCH.md#examples-that-matter).
- Keep receipt time, observation or forecast valid time, period, and publication/fetch status separate. Chart receipt time is not model issuance.
- Missing coverage is not a reason to guess a rain interval, pressure reference level, or publication time.

[Product catalogue](PRODUCTS.md) · [Archive review](https://github.com/hakong/vedur-is-home-assistant/blob/v0.2.1/research/REVIEW.md) · [Core evidence](https://github.com/hakong/vedur-is-home-assistant/blob/v0.2.1/research/CORE_READINESS.md).
