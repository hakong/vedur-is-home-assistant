# Forecast Rain: Millimetres per Interval

**Publish mm, not mm/h.** Hourly forecasts require a known preceding one-hour window. Coarser points still carry temperature, condition, wind, and other available fields.

**Daily:** Keep Vedur's published amount for complete days only. Check for numeric intervals through next midnight with non-decreasing 1/3/6-hour spacing. Replay: 53,965 complete totals kept, 7,339 partial totals withheld. No rain totals for twice-daily snapshots.

| Evidence | What it supports |
| --- | --- |
| Chart UI uses `mm/hr`, `mm/3hr`, or `mm/6hr` without changing the amount | Numbers are amounts. Time labels are a UI heuristic, not explicit interval metadata. |
| Saved 1474 and 6459 forecast pages: 16 daily totals equal the sum of point amounts | Don't multiply by the step length. |
| Nov 20 00:00 point with 0.3 mm belongs to the previous provider day | Supports an interval ending at the displayed timestamp. |
| First day on 1474's page had only one remaining point | A provider daily total can be partial. Don't treat it as a full day. |

**Concrete example:** Station 1474, Nov 21, amounts at 06:00 / 12:00 / 18:00 / next 00:00: **9.9 + 1.3 + 0.1 + 1.2 = 12.5 mm**, exactly the site's daily total. Multiplying each by six would give **75 mm**.

```text
00:00 IG -> 01:00 IG, rain=0.2 -> publish 0.2 mm over 00:00–01:00 UTC
First point / gap / non-IG transition / null -> unknown amount
```

[Captured API rows](../tests/fixtures/forecast-precipitation-evidence.json) · [Provider formatter evidence](../tests/fixtures/forecast-precipitation-provider.json) · [IMO background](https://www.vedur.is/vedur/frodleikur/greinar/nr/841). No rain probability was found in the reviewed chart or station forecast response.
