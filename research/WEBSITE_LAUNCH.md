# November 2026 website cutover

The IMO [launched the new vedur.is on November 17](https://www.vedur.is/frettir/nyr-veduris-kominn-i-loftid/);
the previous site remains at [eldri.vedur.is](https://eldri.vedur.is/). Checked
November 22: 84 recorded probes across the known API families, plus one
valid-hour radio check. This is a spot check against archived evidence, not an
exhaustive test of every location or OpenAPI operation.

## What changed

| Surface | Live result and comparison | Decision |
| --- | --- | --- |
| Website forecast chart `/api/forecasts/highChart/` | Urriðaholt (1474) returned byte-identical `today`/`nextDays` on both hosts. 1470, 31475 and 3470 also returned populated charts on the new host. | Send requests directly to `https://www.vedur.is`; the bare `vedur.is` host returns 308. Keep the same parser, forecast rules and entity IDs. |
| Website latest/details and batch observation/forecast | Both hosts returned identical bodies in the tested pairs. The two POST routes accepted the same `{"ids":[1470,1474,31475]}`. For 3470, individual latest still returns HTTP 200 with body status 404. | Move collector URLs; no source substitution or relaxed quality checks. |
| Website map endpoints | No trailing slash returns 308 on both hosts. The trailing-slash routes return matching GeoJSON: 249 observation and 421 forecast features for the tested bounding box. | Use direct trailing-slash URLs. Membership still does not prove valid observations/forecasts. |
| Website station summaries and page data | `/api/forecasts/station/` still returns `dailyForecasts`, provider icons at 06/12/18/24 and totals; identical across hosts for 1474. The sample first day is partial. The observation page and its Next.js data request work on the new host. | Daily coverage and periods need separate validation. The website deployment does not make these endpoints a versioned public contract. |
| Old page links | The old `/vedur/athuganir/kort/` path now returns 404 on `www.vedur.is`. The new public observation pages also return 404 for 3470 and 3229. | Link fixed observation devices to the documented station record, forecast devices to the new forecast page, and alerts to the new alerts page. |
| [Weather OpenAPI](https://api.vedur.is/weather/openapi.json) | Still 42 paths, version `2026-02-17`. Compared with archived request 237986: five history operations now document ISO 8601 datetime bounds; latest operations and response schemas are unchanged. Capabilities and checked field definitions were byte-identical. | Latest measurements remain on `api.vedur.is/weather`. Use exact UTC bounds for future historical comparisons. |
| Weather observation probes | Stations, AWS 10-minute/hour/day/month/year, raw 10-minute, staffed SYNOP and a valid radio query responded. RODEO collection discovery worked. Raw 10-minute parameter metadata still returned 422; cloud metadata worked but live results depended on requested IDs (404 for the small probe, 200 for the collector batch). | No runtime source or field changes. Raw, staffed and aggregate products retain separate meanings. |
| Legacy XML | Observation and forecast requests in English/Icelandic still returned the same XML product shapes on `xmlweather.vedur.is`; 3470 was omitted in the sample. The [XML guide](https://eldri.vedur.is/media/vedurstofan/XMLthjonusta.pdf) is available on the legacy site. | Continue sampling, without adding a fallback. |
| [CAP OpenAPI](https://api.vedur.is/cap/openapi.json) | Still 13 paths, version `2026-04-14`; only the contact URL changed versus archived request 238226. Active index/detail returned 204; recent history, full message JSON/XML and region/category lookups returned data. | CAP stays on `api.vedur.is/cap`. Empty success remains distinct from feed failure. |

## Examples that matter

- [3229 chart](https://www.vedur.is/api/forecasts/highChart/?stationId=3229):
  HTTP 200 `{"today":[],"nextDays":[]}` on both hosts. The [official observation](https://api.vedur.is/weather/observations/aws/10min/latest?station_id=3229&parameters=basic)
  still returned `t: 4.9` at 22:10 UTC. The station also had empty charts
  throughout the earlier campaign. Keep observation and forecast eligibility
  separate; don't interpret this as a cutover regression.
- For [1474](https://www.vedur.is/api/observations/latest/?stationId=1474),
  latest at 22:00 UTC had `precipitation: null` and `icon: null`. The
  separate detail hour ending at 21:00 held six nonzero readings. Neither
  that older hour nor the wet forecast fills the null latest measurement.
- [Timed AWS history](https://api.vedur.is/weather/observations/aws/10min?station_id=1474&day_from=2026-11-22T21%3A10%3A00Z&day_to=2026-11-22T21%3A30%3A00Z&parameters=all):
  equivalent naive, Z, and +01:00 query boundaries returned byte-identical
  records at 21:10, 21:20 and 21:30 UTC, including both endpoints. All had
  `r: null` and numeric `r_raw`. The bounds filter stored observation
  timestamps; they do not create new averaging or accumulation periods.

## Follow-up campaign

The workstation collector runs November 22 22:18 UTC through December 20 22:18
UTC, using 40 locations (36 physical, four virtual), CAP, and a separate archive.
Weather jobs still use their original cadence, except for eight additional hourly
details requests that revisit a completed rain hour one hour after its earlier
sample. A later sample can reveal a revision; it does not prove finality. Source
labels and job IDs with `gott` remain stable for comparing archives; provenance
records retain the actual URL and final URL. New jobs never request the old host.

The rain timing extension, enabled November 23 at 10:52:51 UTC, queries the same
completed hour at +5, +15 and +30 minutes for stations 1470, 1474, 6472 and 2693
(12 extra requests/hour before backoff). The original later checks stay in place.
Compare receipt times and revisions across these checkpoints before choosing any
HA rain policy. Checkpoints more than three minutes late are logged and skipped, not
silently replayed. The extension is recorded as `rain_timing_enabled` in the
same archive and does not change its stop date.

Expanded November 23 at 11:31 UTC. The archive now also collects:

| Product | Coverage and cadence |
| --- | --- |
| Website rain detail (`detailsByHour`) | All 36 physical stations: in progress, then around +5, +15, +30 and +82 minutes for the same hour. Existing detail jobs also continue. |
| Website observation page data | All 36 physical stations, once per hour, rotating between +7, +17 and +32 minutes. The full page response contains recent hourly totals, daily totals and the separate latest reading. A later page still carries earlier hours for revision checks. |
| Website forecast page data | All 40 locations, including four virtual ones, every three hours. Retains the provider's daily totals and nested forecast points separately from the existing chart API polls. |

The collector rediscovers the website build hourly rather than hardcoding its
JSON URL. The original responses, errors and receipt times remain in the same
archive. This adds about 202 requests/hour before shared backoff while keeping the
existing stop date and disk limits. Use `--all-stations` with the receipt-ordered
rain replay for the broader archive. Collection does not admit observed rain to HA.
The first observation sweep recorded 29 successful pages and seven HTTP 404s.
Station 1's original page data is saved as request 10423; a missing page is
evidence about that fetch, not permanent station classification.

November 23, 18:19 UTC: released five delayed observation jobs after the
unexpected HTML `404`s at 15:09–15:10 (requests 14009–14015). All five returned
HTTP `200` on the first retry (16881–16889). This bounds a **collection gap**,
not the duration of a provider outage. A `404` on an exact, previously successful
official observation route now receives bounded retries (5 minutes initial,
up to an hour), subject to `Retry-After` and the existing host gate. Unproven
routes retain the old delay. Original responses and campaign end are unchanged.

The first campaign archive remains in `../vedur-api-research/data`. New data and
preflight responses are under `../vedur-api-research/campaign-2026-11-22/`.
The cap is 9 GiB with a 4 GiB minimum-free-space stop; the previous 14-day run
used about 3.2 GiB. Current evidence retains the observed-rain deferral. Core
readiness work can proceed while the collector runs.
