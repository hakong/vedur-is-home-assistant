# Measured rain

**Use [official hourly history](https://api.vedur.is/weather/openapi.json), not website observations.** The Met Office recommends `api.vedur.is` for observations.

```text
/weather/observations/aws/hour
  exact station + completed UTC hour
  count_measurements == 6
  numeric r >= 0
  -> publish r in mm; otherwise no new amount
```

- Use the date in `time`, even when `hour` says 24.
- Check around :20, retry around :35 and again around :50 for partial hours.
- Previous values expire 90 minutes after the hour ends. No counter subtraction or website fallback.

[Parser](../custom_components/vedur_is/rain.py) · [Timing](../custom_components/vedur_is/rain_coordinator.py) · [HTTP fixture](../tests/fixtures/official-hourly-rain.json)

## Why history instead of latest?

| December 2026 checks | Result |
| --- | --- |
| [Nine stations](https://github.com/hakong/vedur-is-home-assistant/issues/16#issuecomment-7555542330), Dec 7–9 | All 648 completed hourly totals matched the six ten-minute amounts. 34 wet hours. |
| Reykjavík airport (1477) | All 72 control hours had null rain. Six reports alone don't mean zero. |
| Reykjavík (1470) and Urriðaholt (1474) | A future-labelled hour already held a number after just one report. |
| Gjögur and Sandbúðir | First 13 complete totals seen 8–19 minutes after hour end. |

### Replay: Dec 11–14, 2026

[35 stations, 2,800 station-hours](replay_official_hourly_rain.py). The collector sampled every five minutes. These counts measure what it had seen by each cutoff, not live HA availability.

| After hour end | Website detail | Official latest only | Official complete hour seen by then |
| --- | ---: | ---: | ---: |
| 20 min | 838 | 343 | 1,035 |
| 35 min | 864 | 120 | 1,035 |
| 50 min | 864 | 115 | 1,035 |

The latest row can move on before HA asks. History lets HA request the exact hour.

## Why not combine sources?

| Archived case | Finding |
| --- | --- |
| [Reykjavík, Nov 23, 06:00](https://www.vedur.is/en/vedur/athuganir/1/) | Website detail matched the table: 0.3 + 1 + 1 + 1.3 + 1.4 + 1.3 = 6.3 mm. Only 7 of 17 table hours could be checked on first receipt. |
| [Airport, Dec 7, 22:00](https://www.vedur.is/api/observations/detailsByHour/?stationId=1477&hour=2026-12-07T22:00:00) | Six website zeros, no gauge counter. Across 29 instruments, 4,756 of 5,530 such hours had an explicit null in the table. |
| Gjögur, Dec 11, 22:00 | Official total 0.2 mm. Adding a website reading would give 0.3 mm. |
| Lónakvísl, Dec 12, 23:00 | Official total and all six readings: 0 mm. Website: 24.7 mm. Archive requests 472337 and 472454. |
| Across stations | At :50, 124 of 708 matched hours differed by at least 0.1 mm. Website counter changes disagreed with official totals in 193 of 866 comparisons. |

[Early website comparison](rain_comparison.py) · [Original study](OBSERVED_PRECIPITATION_FINAL.md) · [Archived field trial](https://github.com/hakong/vedur-is-home-assistant/blob/v0.2.1/research/PARALLEL_TRIAL.md)
