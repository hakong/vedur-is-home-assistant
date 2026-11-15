# Forecast precipitation: amounts and intervals

Milestone 7C1, November 15, 2026. Evidence study and pure parser/cache only.
No new HA entities, production/pilot changes, collector changes or source filling.

## Evidence

[Inventory](forecast-precipitation-inventory.json): 40,320 chart polls at 40
locations in the fixed November 1-12 snapshot; 12,235 distinct station/body pairs,
including six empty pairs. Repeated bodies and overlapping arrays are deduplicated
for field counts. There are 421,894 positive and 759,060 zero rain occurrences;
these are repeated forecast valid times across revisions, not independent events.
No missing/null/negative values appeared in these valid points. Tests nevertheless
cover them: this sample cannot establish that the field will always be present.

| Evidence | Finding | Limitation |
| --- | --- | --- |
| Provider chart UI, build `22da3ba6`, module 114893 | Labels the original number `mm/hr`, `mm/3hr` or `mm/6hr` using adjacent timestamps; no rate conversion. | First point uses the next point; an isolated point defaults to one hour. This is a display heuristic, not explicit backend interval metadata. |
| Two saved forecast pages, stations 1474 and 6459 | All 16 daily totals equal unweighted sums of their nested point amounts. All overlapping chart rain values agree. | Each daily table extends one final midnight point beyond its chart. The two products do not have identical coverage. |
| Midnight rows | `2026-11-20T00:00:00`, rain `0.3`, belongs to provider day `2026-11-19`. | Supports an interval ending at the point timestamp; the chart itself supplies no start/end fields. |
| First day of saved 1474 page | Only one remaining point, with a daily total. | A provider "daily" total may describe only the remaining portion, not a complete calendar day. |
| [Older IMO precipitation guidance](https://www.vedur.is/vedur/frodleikur/greinar/nr/841) | Describes accumulated amounts over model-specific one-, three- and six-hour periods. | Historical corroboration, not a specification of the current chart API or IG schedule. |

Concrete example from the [1474 forecast page](https://www.gottvedur.is/en/vedur/spar/1474/),
saved November 14, for November 21:

```text
valid time       source precipitation
Nov 21 06:00             9.9
Nov 21 12:00             1.3
Nov 21 18:00             0.1
Nov 22 00:00             1.2
provider daily total:   12.5 mm
sum of amounts:        12.5 mm
incorrect rate * 6 h:   75.0 mm
```

The [original excerpts](../tests/fixtures/forecast-precipitation-evidence.json)
retain source rows, URLs, response hashes and archive request IDs. The provider
[UI/source evidence](../tests/fixtures/forecast-precipitation-provider.json) keeps
the exact small formatter and verified hashes; full pages/bundle remain local.
`research.precipitation_forecast_study` reproduces the inventory with the fixed
snapshot, archive and optional saved pages. It verifies raw body hashes/sizes;
page comparisons never join separate captures as though they were one model run.

The UI also revealed a structured endpoint:
[`/api/forecasts/station/?stationId=1474`](https://www.gottvedur.is/api/forecasts/station/?stationId=1474).
One captured response contains daily summaries and nested points, but no model
issue time or precipitation probability. It is not adopted as a runtime source.
Probability remains unsupported; absence here is not proof no IMO product has it.

## Implemented interpretation

The combined evidence supports **amounts in mm over a preceding interval**, not
intensity in mm/h. Interval alignment remains an evidence-based interpretation,
not an explicit chart contract. Admit only this narrow case for now:

```text
previous point: 00:00, model ig
current point:  01:00, model ig, precipitation 0.2
result: 0.2 mm over 00:00-01:00 UTC
```

Both endpoints must be adjacent whole-hour IG points in the same reply. Preserve
the number without division/multiplication, and retain explicit start/end times.
First points, missing hours, off-grid times, model transitions and ECM 3/6-hour
points have unknown admitted amounts, with finite raw values and rejection reasons
retained separately. A gap must not silently become a longer accumulation period.
No daily sum, interpolation, rate or probability is manufactured. Zero is valid;
null, absent, invalid and negative values remain unknown independently of other
forecast fields. Rain amounts do not override the provider condition icon.

Cache comparison tracks validated IG rain content independently of whether a
predecessor currently establishes its start. Thus trimming/restoring a preceding
point does not renew content age; an actual future rain revision or withdrawal
does. This does not admit boundary-less values for presentation.

## Verification and next step

Captured examples plus synthetic faults test quantity, midnight alignment,
unknown intervals/values, overlaps, revisions and cache trimming. The full
four-station [4,032-poll replay](forecast-replay.json) now also asserts same-point
rain lineage and same-model one-hour boundaries. Its availability and content-age
results are unchanged. These are parser/cache checks, not HA forecast acceptance.

Verification: **270 tests passed**, including 17 new precipitation regressions,
in the pinned HA 2026.11.0 image with external networking disabled. Changed Python
passes Ruff. Existing research/HA resource and framework warnings remain.

Next: **7C2 observed precipitation**. Revisit official ten-minute `r`, cumulative
`r_raw`, Gottvedur preceding-hour values, publication delays and revisions using
what was available at each receipt time. Do not transfer this forecast contract
to observations or combine observations to fill forecasts. Longer forecast
intervals/daily totals remain deferred until boundaries and completeness are
defensible; forecast transport, independent expiry and HA presentation also remain.
