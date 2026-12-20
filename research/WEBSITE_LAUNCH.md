# Website Cutover: November 2026

**Use `https://www.vedur.is` for website JSON.** The move from Gottveður preserved tested response shapes. Official weather and CAP stay on `api.vedur.is`; XML stays on its own host.

| Surface | Comparison |
| --- | --- |
| Website chart, latest, details, and batch | Tested old/new replies matched, including the HTTP 200 / JSON 404 no-data case. Use `www` directly; bare host returns 308. |
| Map GeoJSON | Trailing slash avoids redirects. Tested bounds returned 249 observation and 421 forecast features on both hosts. |
| Website station forecast / page data | Provider daily totals and nested points still exist. Initial day can be partial. Not a documented versioned contract. |
| [Weather OpenAPI](https://api.vedur.is/weather/openapi.json) | 42 paths. Five history endpoints documented ISO bounds; latest schemas unchanged. |
| [CAP OpenAPI](https://api.vedur.is/cap/openapi.json) | 13 paths. Contact URL changed, not the sampled response contract. |
| Old public observation paths | Some return 404. Fixed observation links can use station records; keep chart and alert links separate. |

## Examples That Matter

| Query | Captured result |
| --- | --- |
| [3229 chart](https://www.vedur.is/api/forecasts/highChart/?stationId=3229) vs [3229 AWS](https://api.vedur.is/weather/observations/aws/10min/latest?station_id=3229&parameters=basic) | Chart `{"today":[],"nextDays":[]}`; AWS had `t: 4.9` at 22:10. Products are independent. |
| [1474 latest](https://www.vedur.is/api/observations/latest/?stationId=1474) | 22:00 had `precipitation: null, icon: null`; six wet details belonged to an older hour, not the latest row. |
| [AWS history 1474](https://api.vedur.is/weather/observations/aws/10min?station_id=1474&day_from=2026-11-22T21%3A10%3A00Z&day_to=2026-11-22T21%3A30%3A00Z&parameters=all) | Equivalent naive, Z and +01:00 bounds returned 21:10, 21:20 and 21:30 UTC, inclusive, all `r: null`. |

## Four-Week Capture

**Nov 22 22:18 → Dec 20 22:18 UTC**, 36 physical + four forecast-only sites, plus CAP.

- Rain details: in-progress and same-hour revisits near +5, +15, +30 and +82 minutes across all physical stations.
- Observation page data: hourly, rotating +7/+17/+32. Forecast page data: all 40 sites, every three hours.
- Full URLs, receipt times, revisions, and failures retained. Historical job names don't choose a host. Checkpoints missed during backoff aren't backdated.

[Archive review](https://github.com/hakong/vedur-is-home-assistant/blob/v0.2.1/research/REVIEW.md) · [Rain comparison](RAIN_COMPARISON.md).
