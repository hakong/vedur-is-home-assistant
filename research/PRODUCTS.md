# Product classification and temperature contract

Milestone 2, November 13, 2026. This is a research result, not an implemented HA
contract or an approved source strategy. It uses the November 12 snapshot audited
in [REVIEW.md](REVIEW.md); no new observation polling or production changes were
needed. Station metadata and weather data originate from the Icelandic
Meteorological Office; this analysis is independent and unofficial.

The [API quirks register](API_QUIRKS.md) collects known anomalies, semantic traps,
unresolved contracts and collection limitations with their consequences.
The [website cutover recheck](WEBSITE_LAUNCH.md) covers the November 17 launch;
Gottvedur below refers to the same website product sampled before launch.

## Product catalogue

Paths below are relative to each API root. **Candidate** means worth considering,
not approved. **Investigate** identifies a blocking question. **Defer** preserves
a later use case; **out of scope** excludes it from this weather rebuild.
The local `profiles/documented-endpoints.csv` enumerates the individual schema
operations; `profiles/endpoints.json` records actual requests and outcomes.

| API/product family | Disposition | Meaning and limitation |
| --- | --- | --- |
| Official `/stations`, `/stations/{id}` | Candidate: identity | IDs, coordinates, type, owner, elevation and operational dates. Active does not mean reporting now; name does not uniquely identify a station. |
| Official `/parameters`, `/capabilities`, `/openapi.json` | Candidate: contracts | Product-specific definitions and schema. Capture versions, not just documentation URLs. Raw ten-minute parameter-description requests returned 422 in this campaign. |
| Official `/observations/aws/10min/latest` | Candidate: temperature | One latest processed AWS row per returned station. Fields can arrive late at an unchanged timestamp. Processed does not imply quality checked. |
| Official `/observations/aws/hour/latest` | Defer | Different field periods; unfinished hours have future-labelled rows and revisions. Not a drop-in replacement for ten-minute observations. |
| Official `/observations/aws/{aggregation}` history; day/month/year latest | Defer | Historical observations and statistical summaries, not forecasts. Query limits and completed-period semantics need validation before use. |
| Official `/observations/aws/raw/10min` and `/latest` | Defer | Instrument/raw fields, counters and anomalous timestamps. A missing processed value is not permission to substitute a similarly named raw field. |
| Official `/observations/aws/raw/cloud/1min` and `/latest` | Defer | Instrument cloud products; not already a HA weather condition. |
| Official `/observations/synop`, `/latest`, `/{aggregation}` | Defer | Staffed observations and summaries, coded visibility/cloud/weather, differing schedules. Separate product contract required. |
| Official `/observations/radio` | Out of scope | Upper-air observations; not the first surface-weather use case. |
| Official `/rodeo/*` discovery, collection, location, area and cube operations | Defer | Alternate EDR/WIGOS access, not polled. Documentation excludes Vegagerdin and some other stations; not a coverage-equivalent replacement. |
| Gottvedur `/api/map/{observation,forecast}/boundary` | Candidate: discovery only | Map membership changes. Listed forecast locations can be virtual; membership is not a measurement capability or freshness guarantee. |
| Gottvedur `/api/observations/latest/` | Candidate: comparison | Individual latest observations. Numeric coverage is useful but can include very old data; HTTP 200 can carry a provider error. Field periods are not established by names. |
| Gottvedur `/api/observations/observationStations/` | Investigate | POST batch product. Individual/batch rain disagreement prevents assuming the products are equivalent. Not admitted as a fallback. |
| Gottvedur `/api/observations/detailsByHour/` | Investigate later: rain | Detailed readings needed for interval comparisons. Current/previous-hour sampling misses some late final readings. |
| Gottvedur `/api/forecasts/highChart/` | Candidate later: forecast | `today` and `nextDays` series, model labels and variable steps. **No run timestamp** in the audited bodies; see [7A](FORECAST_CONTRACT.md). Verify each field's period independently. |
| Gottvedur `/api/forecasts/forecastStations/` | Investigate later: forecast | POST batch `hourlyForecasts`/`nextDaysForecasts`; do not infer equivalence from similar labels. |
| XML `type=obs` | Candidate: comparison | Hourly/three-hourly product with explicit station validity; documented upstream blending of staffed and automatic observations. |
| XML `type=forec` | Candidate later: forecast | Forecast points, text conditions and variable spacing. Not measured current conditions. |
| XML `type=forec-info`, `type=txt` | Defer | Model information and textual forecasts; documented but not collected in this campaign. |
| CAP `/capbroker/active/category/{category}`, `/active/detailed/all` | Candidate later: alerts | Active index/detail feeds. Empty success and failed retrieval are distinct. |
| CAP `/capbroker/sent/from/.../to/.../category/{category}`, `/sender/.../identifier/.../sent/.../{json,xml}` | Candidate later: alerts | History and versioned full messages, including references. Alert/Update captured; other lifecycle types still need tests. |
| CAP `/capcreator/forecast_regions`, `/forecast_region/{area_id}` | Defer: geography | Region metadata, not station measurements. Collection of the list alone does not validate point-in-region behaviour. |
| CAP `/categories`, `/lat/.../long/.../srid/.../distance/...`, `/capbroker/active/feed/{category}`, `/meteoalarm/*` | Defer | Alternative discovery/geographic/feed access, not independently validated by this campaign. |

This covers the saved weather/CAP schemas and known website/XML families, not an
exhaustive discovery of undocumented website routes. In particular, no Gottvedur
OpenAPI contract was captured. Source definitions: [weather schema][schema],
[CAP schema][cap], [XML guide][xml]; request evidence is in the local snapshot.

## Station identity and observed temperature coverage

The [temperature inventory](temperature-inventory.csv) contains all 40 selected
locations against the three candidate observation products: 108 sampled pairs
and 12 deliberately unsampled pairs for four virtual forecast locations. Owner
and station type are retained as returned, including imperfect provider strings.
No names, nearby stations or WIGOS identifiers are used to merge IDs.

Important identity example: catalogue request **105** lists both Reykjavik **1**
(staffed) and **1470** (automatic), sharing a name, almost identical coordinates
and the same WIGOS ID. That is not proof their observation products are equivalent.
Arnarnesvegur is **31109**, not **1482** (Reykjavik Vidalur). A type of `ur` does
not justify discarding Gottvedur temperatures for **931**; investigate that
product's provenance before asserting which physical instrument supplied them.

| Candidate | Selected physical IDs ever returning numeric temperature | Numeric IDs missed compared with the union of the three products |
| --- | ---: | --- |
| Official processed ten-minute | 29/36 | 1, 178, 293, 931 |
| Gottvedur individual latest | 30/36 | 3470, 3229, 26400 |
| XML observations (English) | 30/36 | 3470, 4271, 931 |

The union is **33**, not 36. None supplied numeric temperature for 31109, 51350
or 51351 in this snapshot. These are sample results, not permanent capability
declarations, and do not establish extra geographic coverage: some IDs may
represent overlapping sites or upstream aliases.

The CSV partitions attempts into: no usable response, omitted station, invalid
record/time, no numeric temperature, or numeric temperature. The first category
includes provider no-data responses as well as transport/server/parser failures;
it must not be described as an outage percentage. Numeric fractions count polls,
including repeats, not time-weighted uptime. Age is separate and has no expiry
threshold applied. Blank counts for unsampled products are not zeros.

Selected examples, numeric polls / attempts and median numeric age in minutes:

| Station | Official ten-minute | Gottvedur latest | XML observations |
| --- | --- | --- | --- |
| 1474 Urridaholt | 3021/3022; 8.5 | 3022/3022; 13.8 | 3014/3017; 34.4 |
| 31475 Kauptun | 3021/3022; 13.5 | 3022/3022; 19.3 | 3009/3017; 34.4 |
| 3470 Akureyri police | 2812/3022; 8.5 | 0/2876 | 0/3017 |
| 6975 Sandbudir | 3021/3022; 34.0 | 3022/3022; 44.2 | 2899/3017; 38.6 |
| 2693 Gjogur | 1401/3022; 558.5 | 3022/3022; 2329.0 | 316/3017; 39.4 |

Gjogur demonstrates why completeness alone is misleading. XML looks younger
partly because it rejects many records; Gottvedur keeps returning old numbers.
The early no-data backoff also means the candidate request opportunities differ.

## Candidate temperature contract

These are evidence-based constraints for the next design review, not new sensor
code. The official ten-minute product remains a promising *candidate*, not yet a
choice for all fields or all stations.

| Aspect | Established meaning / required distinction |
| --- | --- |
| Value and unit | Official `t`: air temperature averaged over one minute, Celsius (parameter request **108**, captured excerpt already tested). Ten-minute product spacing does not make this a ten-minute temperature average. |
| Timestamp | `time` identifies the observation, not our fetch or database update. Preserve the original alongside any interpreted timestamp. The checked schema describes a date-time but gives offset-free examples and no timezone statement. |
| Measurement period | One-minute averaging is documented; exact start/end alignment relative to `time` is not verified here. Do not invent a precise interval boundary. |
| Retrieval window | Schema request **104** says latest ten-minute/hourly observations may be up to 24 hours old. This is a server selection window, not a safe display age. |
| Quality | Capabilities request **107** says most ten-minute data is not yet quality checked. Do not describe it as verified merely because it is processed. No per-temperature quality flag was established. |
| Missingness | Preserve absent field, null, invalid value, invalid record and station omitted as distinct diagnostics. None is zero. Zero/negative temperatures are valid numeric candidates. |
| Revisions | Same-station/same-time data can change: requests **1202/1242** change `t` from null to 10.1. Re-evaluate the body, not only its timestamp. |
| Station/source | Tie each value to its requested station, endpoint/product and measurement time. No field filling from another API, hour or nearby station is justified by this contract. |
| Numeric validity | The schema permits number/null. A future integration parser should reject booleans, nonfinite values and unexpected strings; the research parser's numeric-string tolerance is necessary for XML, not a JSON production rule. Do not silently clamp or round into a plausible value. |

### Explicitly unresolved before sensor implementation

- **Timezone and boundaries:** the age analysis still assumes UTC for naive
  timestamps. Neither the checked schema nor XML guide explicitly settles this.
  Verify against a provider-labelled UTC/GMT presentation or obtain clarification;
  preserve that evidence. Iceland's local time alone is not an API contract.
- **Freshness:** distinguish documented cadence, observed cadence and outages.
  A regular 60-minute station and a failed ten-minute station are not equivalent.
  Compare proposed limits against replayed data without learning permissive limits
  from long gaps. Do not copy the API's 24-hour retrieval window into HA.
- **Partial rows and failed fetches:** decide whether to clear a missing field or
  retain its last usable measurement with its original time. If retaining it,
  distinguish that state from a fresh successful measurement and still expire it.
- **Provenance/coverage losses:** fewer APIs avoid our field-level blending, but
  the XML guide explicitly documents upstream blending at shared locations.
  Gottvedur's mixed schedules and manual/automatic fields also require review;
  similarly named fields are not an established equivalence contract.

Forecast intervals, rain, visibility/cloud codes, pressure reference levels and
CAP cancellation/expiry retain the explicit later dispositions above. This
milestone does not silently admit them as understood fields.

## Reproduction and next review

The committed CSV is generated, not hand-maintained:

```sh
python3 -m research.temperature_inventory \
  --audit ../vedur-api-research/analysis/2026-11-12-review/audit.json \
  --stations ../vedur-api-research/analysis/2026-11-12-review/profiles/selected-stations.json \
  --output research/temperature-inventory.csv
```

The audit records its snapshot/cutoff and checks raw body hashes. Inventory tests
verify missing versus unsampled, revision counts, outcome accounting, old/future
values and identity preservation. They test reporting, not yet HA behaviour.

Update November 13: [milestone 3](SOURCE_STRATEGY.md) now compares sources and
dynamic locations, with a recommendation awaiting user review. It adds provider
UTC evidence and recommends a documented interpretation of observation `time`,
without claiming that exact averaging boundaries are settled. HA state/expiry
design remains milestone 4, before feature coding.

[schema]: https://api.vedur.is/weather/openapi.json
[cap]: https://api.vedur.is/cap/openapi.json
[xml]: https://eldri.vedur.is/media/vedurstofan/XMLthjonusta.pdf
