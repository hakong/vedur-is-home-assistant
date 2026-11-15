# Forecast evidence and first implementation boundary

Milestone 7A, November 14, 2026. Completed study, not forecast runtime support.
Milestone 6's bounded observation pilot needs no expansion before this work.
Production, the collector and the running pilot are unchanged.

November 15 follow-up: [7B parser/cache implemented and replayed](FORECAST_PARSER.md).
The recommendations below record the original study; HA exposure remains pending.

## Decision

Use **Gottvedur chart forecasts as a separate forecast product**, initially at
1474. Do not fill observations with forecast values, attach XML run times to
Gottvedur points, or synthesize missing hours. First implement and test a strict
point parser/cache before adding HA forecast entities. Precipitation, daily
summaries and current-looking forecast state require separate acceptance work.

This is a narrower recommendation than the old integration, not a claim that
Gottvedur is documented or meteorologically more accurate than XML. Its explicit
day/night codes and richer points are useful; its missing run identity is a real
limitation. One source per product avoids our cross-source field filling; IMO
itself combines forecast models in this product.

## What the archive actually shows

[Inventory](forecast-inventory.json): all **40,320 individual chart requests** for
40 locations, November 1-12; 3 transport failures, 12,235 distinct valid
station/body pairs. SHA-256 and archived body sizes were checked when reading.
Contents count distinct station/body pairs, not independent forecasts or uptime.
35 locations supplied points at least once; five remained empty. Repeated empty
responses are included in each station's poll accounting, not discarded.

| Finding | Concrete evidence | Required behaviour |
| --- | --- | --- |
| `today` and `nextDays` overlap | Request 47, 1474: both start `2026-11-02T00:00:00`, T=9, wind=6, icon=`LightRain`. 256,809 identical overlaps, no conflicts seen. | Collapse only identical duplicates. A future conflict must be diagnosed, not resolved by accidental array order. |
| No issue/run time or station ID in chart body | Every valid body has only `today`/`nextDays`. Rows carry `model`, `time` and values. | Preserve requested station, receipt time, valid time and model label separately. `ig` is not a run ID; HTTP success is not proof of a new forecast. |
| Same model/time can change | Requests 47 -> 244: same `ig`/Nov 2 00:00, icon `LightRain` -> `Overcast`, pressure 1025 -> 1026, humidity 98 -> 99. | Re-evaluate the full response, not only timestamp/model. Do not call this a same-*run* revision: the run is unknown. |
| Variable resolution | Request 47: `ig` Nov 4 18:00 -> `ecm-is` 21:00. Archive steps are 1h, 3h and 6h. | Preserve actual timestamps; no interpolation, repeating points or pretending every item is an hourly interval. |
| Missingness follows model for one field | All 343,545 sampled `ecm-is` points have humidity null; 837,409 `ig` points have numeric humidity. Temperature/dew point/wind/pressure remain numeric. | Omit humidity alone. Do not copy the last value, substitute another source or calculate it from dew point. |
| Calm direction sentinel | Request 23765, 6222: Nov 6 15:00, wind=0, direction=-99. 201 out-of-range direction occurrences in distinct bodies. | Invalid bearing stays unknown, not modulo 360; other fields survive. |
| Icons are independent information | Request 47 has `LightRain` with precipitation 0; request 4300 includes `ClearSkyNight`. | Use explicit provider codes; do not override from rain amount, temperature or fixed clock hours. |
| Coverage is not station capability forever | 3229: 1,008 empty responses. 3470: 827 empty then 181 nonempty responses. 1474/31475: 1,008 nonempty each. | Empty is not an API failure, zero weather or permission to choose another station silently. |
| The batch endpoint is a different presentation | Request 103 has sparse `hourlyForecasts` and mostly noon `nextDaysForecasts`; no daily high/low contract. | Do not use it as a drop-in chart replacement or call noon temperature a daily maximum. |

[Excerpts](../tests/fixtures/forecast-evidence.json) preserve URLs, receipt times,
original selected rows and raw-body hashes. Examples can be queried with
`https://www.gottvedur.is/api/forecasts/highChart/?stationId=1474`, but a live reply
will differ. Analysis includes 211,666 changed overlapping points with the same
model label; repeated snapshots are not distinct meteorological events.

At the first receipt of each distinct nonempty body, its first point is **15-60
minutes in the future**, not a current observation. Last-point horizon spans
roughly 162-186 hours. Response changes occur about hourly or sooner, partly
because the leading point moves; that is **not** a measured model update cadence.

## Meaning and HA admission

| Field | Meaning/unit supported here | First implementation disposition |
| --- | --- | --- |
| `time` | Forecast valid instant; offset-free timestamps interpreted as UTC, explicitly a convention, not an offset supplied by JSON. | Preserve raw time and parsed UTC. Reject malformed/date-only/duplicate conflicts. Never use receipt time as valid time. |
| `model` | Provider label `ig` or `ecm-is`; not issuance. | Retain per point, including transitions. Do not claim one model/run for the whole response. |
| `temperature`, `dewPoint` | Forecast Celsius values at the labelled time; averaging window not established. | Preserve finite JSON numbers; no observation averaging metadata borrowed. |
| `windSpeed`, `windDirection` | Provider forecast m/s and numeric bearing; -99 is unusable. | m/s with HA override support; direction only in range and meaningful with nonzero wind. No inferred gusts. |
| `humidity` | Percent, optional per point. | Only finite 0-100 values; retain rejection diagnostics, no clamping/filling. |
| `pressure` | hPa; reference level not established by chart labels. | Preserve raw in research; defer HA exposure until reference level is verified. |
| `icon` | Provider condition including explicit day/night variants. | Exact allowlist translation, raw code retained; unknown omitted, not `exceptional`. |
| `precipitation` | Numeric values exist, but spacing alone does not establish their accumulation interval. | Defer amount/rate exposure and totals. Do not infer period from the next/previous point without evidence. |
| Probability | No probability field in any chart point in this sample. | Absent, never derive from humidity, icons or precipitation amount. |

The [provider page](https://www.gottvedur.is/en/vedur/spar/1474/) labels wind m/s,
dew point Celsius, humidity percent and pressure hPa. Its translations include
**both mm/hr and mm/3hr**, so the generic rain-axis label is insufficient for an
interval contract. A [minimal page excerpt](../tests/fixtures/forecast-page-evidence.json)
records the November 14 check and full HTML digest. Exact wind averaging periods
and forecast pressure reference level still need primary-source confirmation.

For the 19 observed codes, the proposed exact mapping is:

| Provider codes | HA condition |
| --- | --- |
| ClearSky / ClearSkyNight | sunny / clear-night respectively |
| PartlyCloudy, PartlyCloudyNight | partlycloudy |
| Cloudy, CloudyNight, Overcast | cloudy |
| LightRain, Rain, RainShowers, RainShowersNight | rainy |
| LightSleet, Sleet, SleetShowers, SleetShowersNight | snowy-rainy |
| LightSnow, Snow, SnowShowers, SnowShowersNight | snowy |

This is observed vocabulary, **not a complete enum**. Broader older mappings are
not automatically admitted. No solar calculation is needed for these explicit
icons. XML comparison requests 8/9 contain `atime`, `ftime` and text `W`, but
the [XML guide](https://www.vedur.is/media/vedurstofan/XMLthjonusta.pdf) describes
changing model mixtures/steps; XML is not a source of missing chart metadata.
An independently supported XML product would need its own contract and solar
day/night tests for clear-sky text (issue #5).

## New candidate, not yet a solution

The November 14 page also embeds `stationForecast.dailyForecasts`, with highs,
lows, rain, icons by time and nested forecasts. This was **not polled by the
collector**. Its `forecastTime` matches chart valid time, not model issuance.
Its first displayed day groups next-day midnight under the previous
`forecastDate`; the captured high and low both equal its only remaining -5 C
point. Full-day boundaries/completeness cannot be assumed from these names.
Locate and audit its structured endpoint before rejecting provider summaries
or replacing them with our own calculations. No new continuous polling added.

## Next bounded implementation and gates

7B: implement a pure forecast model/parser and bounded cache for 1474, with the
admitted fields above. Test actual excerpts plus synthetic HTTP-200 errors,
duplicate conflicts, missing fields, revisions, expired fetches and future valid
times. Keep the four-station observation/CAP pilot unchanged.

Before HA weather entities: choose a demonstrable freshness policy that openly
states model age is unknown; independent expiry is mandatory. A short fetch TTL
alone cannot prove upstream freshness. Test unchanged/stuck horizons and failed
fetch retention. Decide how to expose irregular later points without misleading
an hourly consumer; a contiguous one-hour-only initial horizon is preferable to
fabricated resolution. Do not silently put a future temperature in a current
observation slot. Forecast-only naming/valid-time metadata must remain clear.

HA requires UTC forecast times, native units and distinguishes precipitation
**amount** from probability. It provides separate forecast feature flags; no
need to enable daily/twice-daily summaries in the first slice.
[HA weather contract](https://contributors.home-assistant.io/core/entities/weather/).

7C: investigate precipitation independently (issue #4): interval alignment,
variable steps, model boundaries, missing/overlapping periods, complete-day
totals and observation amount/rate semantics. Current and forecast rain must not
share an assumed contract. Later: validate the provider daily-summary candidate.

## Verification

`research.forecast_study` reproduces the inventory/excerpts from the fixed
`../vedur-api-research/analysis/2026-11-12-review/snapshot.sqlite3` and raw archive
`../vedur-api-research/data` using `--snapshot`, `--archive`, `--output` and
`--examples`. `research.forecast_page_evidence` extracts the small page fixture
from the saved HTML; it makes no network requests. Bulk bodies stay local.
The one-off HTML is retained locally as ignored
`config/forecast-page-2026-11-14.html`, not committed or used by the integration.

Tests distinguish captured examples from synthetic faults. They validate this
audit and interpretation, **not yet a forecast parser, HA service or forecast
accuracy**. All 221 tests passed in pinned HA 2026.11.0 with external network
disabled, including 16 new forecast evidence/audit checks. Changed Python files
pass Ruff; existing framework/resource warnings remain. No production changes,
pushes or release. Weather data is from IMO;
this independent work is unofficial and neither created nor endorsed by IMO.
