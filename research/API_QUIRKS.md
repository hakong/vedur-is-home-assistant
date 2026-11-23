# API quirks and correctness traps

Compiled November 13, 2026 from the audited November 12 snapshot and the two
November 8 historical probes. This is the known-issues register, not a claim that
every endpoint, station or season has been tested. Some entries are normal product
semantics that our integration must respect, not provider bugs.

**Observed** means present in captures; **documented** means stated by the
provider; **open** means the interpretation or policy is unresolved. Proposed
handling below is not a statement that the rewrite already implements it.
Endpoint roots and the full disposition list are in [PRODUCTS.md](PRODUCTS.md).
The [November 22 recheck](WEBSITE_LAUNCH.md) covers the host cutover; older
request URLs below reflect what was actually captured.
The [concrete request/response table](#concrete-requests-and-responses) below
provides captured examples, not invented illustrations, for the main traps.

## Identity and metadata

| Endpoint / status | Behaviour or trap | Consequence / proposed handling | Evidence |
| --- | --- | --- | --- |
| Official `/stations`; observed | Different IMO IDs can share a name, coordinates and even WIGOS ID: Reykjavik 1 and 1470. | Do not deduplicate by name/WIGOS or assume identical products. Preserve IMO ID and source product. | Request 105; product report |
| Official `/stations?active=true`; observed | Active station metadata can coexist with absent or very old measurements. | Active is not a live-data health check. Assess each response and measurement separately. | Catalogue plus temperature inventory, e.g. 2693/31109 |
| Official `/stations` versus Gottvedur latest; observed | Catalogue type does not always describe the returned observation: IDs classed as staffed can carry `isManned: false`; precipitation-type 931 has Gottvedur temperature. | Keep catalogue type and record-level provenance separate. Do not claim a particular physical instrument without resolving aliases. | Profiles: metadata, fields, selected stations |
| Official `/parameters`; observed | Asking for definitions for `/observations/aws/raw/10min/latest` returns HTTP 422, although the data endpoint works. | A missing dictionary does not mean no raw data exists; do not invent raw-field semantics. | Endpoint profiles: both locale jobs, 22 HTTP 422 responses |
| Gottvedur `/api/map/{observation,forecast}/boundary`; observed | Catalogue size changed markedly during collection: observation features 122 -> 248; forecast features 220 -> 420. | Do not hardcode catalogue membership or interpret every new entry as a new instrument. Virtual forecast places are not observation stations. | Requests 155168/159762 and 155170/159764 |
| Official `/rodeo/*`; documented | Uses WIGOS identifiers and excludes Vegagerdin and some other stations. | Not an interchangeable alternate URL for the IMO-ID API. | Archived weather schema, request 104 |

## Official observations

| Endpoint / status | Behaviour or trap | Consequence / proposed handling | Evidence |
| --- | --- | --- | --- |
| `/observations/aws/10min/latest`; observed | A row arrives with wind but null temperature, then gains temperature without changing `time`. | Re-evaluate response contents; timestamp-only deduplication loses valid updates. | 3470, requests 1202/1242; 103 null-to-temperature revisions in the audit |
| `/observations/aws/10min/latest`; observed | Stations on the same endpoint advance at different intervals: common ten-minute steps, but also regular 30/60-minute steps and interrupted sequences. | Endpoint name is not a per-station reporting guarantee. Do not infer a slow schedule from an outage. | Audit: 2862, 6975, 2693, 26400 |
| AWS ten-minute/hourly latest; documented and observed | Latest can be up to 24 hours old. Stations can be omitted entirely even in an otherwise successful batch. | Check requested IDs and measurement age; HTTP success is neither completeness nor freshness. | Schema 104; audit omitted rows and age distributions |
| `/observations/aws/hour/latest`; observed | At 20:18 a record already says 21:00. The same row changes as `count_measurements` rises from 1 to 2 to 3. | It is an evolving hour, not a completed measurement at 21:00. Do not use its timestamp as proof of freshness/completeness; six samples is not universal either. | Requests 125479/125572/125717 |
| AWS ten-minute/hourly fields; documented | `t` in the ten-minute product is a one-minute average; `f` is a ten-minute mean. `fg` spans ten minutes or an hour depending on product; SYNOP gust spans three hours. | Define units and periods per product and field, not via one global field-name dictionary. | Parameter definitions; requests 108/110; SYNOP definitions |
| AWS `p`/`ps`; documented | Sea-level and station-level pressure have the same unit but different reference levels. | Never fill one from the other solely because both are hPa. | Parameter definitions |
| AWS ten-minute/hourly `r`; observed | Corrected precipitation was null throughout the latest sample and two bounded history probes, including wet periods represented elsewhere. | Missing is not dry. Do not expose zero or claim the API never supports rain outside this sample. | Field profiles; 1,152 ten-minute and 192 hourly historical rows |
| AWS `r_raw`; documented | It is a gauge accumulation since reset, not a ten-minute amount or instantaneous intensity. | No direct mapping to mm/h; deriving amounts would need reset/correction and interval rules. | Parameter definitions and captured `r_raw: 361.83` versus `r: null` |
| `/observations/aws/raw/10min/latest`; observed | Biskupshals 34326 returned year 2140 while processed observations continued normally. Raw fields can also be instrument-specific numeric strings. | Validate dates/types; do not treat raw and processed feeds as interchangeable or conclude that the physical station has failed. | Request 125764; raw field profiles |
| `/observations/aws/raw/cloud/1min/latest`; observed | Selected ceilometers' sampled timestamps usually advance by ten minutes despite `1min` in the URL. | Do not promise one-minute delivery or infer cloud-cover semantics from the endpoint name. | Station-product profiles for 51350/51351 |
| `/observations/synop/latest`; observed | Visibility 65 is a code meaning 15 km; cloud amount 8 means eight oktas, not 8%. | Use the correct code/scale definition before presenting a physical value. | Request 879, with provider descriptions |
| Observation date components; observed | Previous date plus `hour: 24` corresponds to next-day midnight in ISO `time`. | Do not reconstruct an invalid 24:00 datetime or shift a day accidentally. | Request 879 |
| AWS history; observed, interpretation open | Gjogur's November 5 00:00 row has `created_time` November 6 11:30, while history later contains a full day that live polling did not see. | Consistent with late ingestion/backfill, not proof it was available in real time. Preserve observation time; do not display old backfill as newly measured weather. Exact `created_time` contract remains open. | Separate November 8 history probe, ten-minute body hash `684bfcc0...`, plus earlier live profiles |
| AWS history date-time bounds; documented and observed | `day_from`/`day_to` now accept exact timestamps. Sending unsupported `start_time`/`end_time` instead returned HTTP 200 and an unrelated 2019 row. | Verify returned rows actually fall within the requested range. Filter by known parameter names and never treat a valid status as evidence of correct bounds. | [Cutover probes](WEBSITE_LAUNCH.md#examples-that-matter), November 22, 1474 |

## Gottvedur and XML observations

| Endpoint / status | Behaviour or trap | Consequence / proposed handling | Evidence |
| --- | --- | --- | --- |
| Gottvedur `/api/observations/latest/`; observed | HTTP 200 can contain a JSON error with `status: 404`. A separate forecast batch capture has HTTP 200 with body status 500. | Inspect the application response, not only HTTP status. Expected no-data must not trigger the same policy as server failure. | Requests 191732 and 157080 respectively; examples E8/E9 |
| Gottvedur latest; observed | A numeric value can keep arriving successfully for days without a new measurement. Gjogur's median sampled temperature age was 2,329 minutes. | Never refresh measurement age on fetch success. Separate connectivity, presence and freshness. | Temperature inventory |
| Gottvedur latest versus official hourly/ten-minute; observed, meaning partly open | At one identical station/time, gust was 0.8 m/s in ten-minute data but 1.4 in hourly data and Gottvedur. | Differences can be period selection, not incorrect arithmetic. Gottvedur off-hour gust periods still need validation. | Requests 88575/88622/88725 |
| Gottvedur latest and processed AWS; observed | Humidity exceeds 100: up to 109% in these profiles; official hourly reaches 163% and raw 230.3%. | Provider output can be physically suspect. Adopt an explicit quality policy; do not silently clamp or change units. | Field profiles, station 6975; Gottvedur raw response 127712 confirms 109% |
| Gottvedur latest; observed | Manual `visibility`/`cloudCover` can be codes: 65 and 8, matching SYNOP's 15 km and eight oktas. Forecast-map cloud cover also has values such as 70/100. | Same-looking field names across products do not establish the same scale. | Requests 879/906; forecast-map field profiles |
| Gottvedur `/api/observations/observationStations/`; observed | Batch rows omit current temperature/humidity/pressure; all sampled gust values are null. | It is not simply a cheaper batch version of the individual endpoint. | Batch field profiles |
| Gottvedur batch versus individual latest; observed | Same station/time precipitation is null individually but zero in the batch. | Batch zero is not proof of measured dry weather; do not fill the null automatically. | Kauptun, requests 88739/89482 |
| Gottvedur `/api/observations/detailsByHour/`; observed, interpretation open | Current/recent requested hours can be empty or incomplete while delayed readings are still arriving. Final receipt-ordered study: 335 matching polls, 198 distinct station/end times, 80 wet; overlapping windows are not independent events. | Query sufficiently completed periods for validation. A preceding-hour amount is not an instantaneous rate; do not invent missing readings or intervals. | [Final rain review](OBSERVED_PRECIPITATION_FINAL.md); selective coverage, collection timing remains a blind spot |
| Gottvedur latest rain; observed | Same-time null can become numeric; numeric zero can still be hours old. | Do not deduplicate by timestamp or treat successful fetch/zero as current dry weather. | [Final captured cases](../tests/fixtures/observed-precipitation-final.json): requests 211/300 (null to 0.1), 238051 (zero aged 178.79 min) |
| Official ten-minute `r_raw`; observed, cause open | 1,613 decreases at advancing timestamps; one drops from 54,692.52 to 625.53 while corrected `r` remains null. | Do not infer rainfall, automatically label resets or clamp decreases to measured zero. | [Final rain review and request excerpts](OBSERVED_PRECIPITATION_FINAL.md#concrete-responses), requests 245328/245376 |
| XML `type=obs`; observed | `valid="0"` station elements can have current-looking timestamps, errors and empty measurements. Stations can also be omitted entirely. | Check validity, error and field content, not just time. Missing and invalid are different diagnostic outcomes. | Request 125767; temperature audit |
| XML `type=obs`; documented | Some locations automatically blend staffed and automatic observations; default hourly and optional three-hourly products differ. `anytime=1` can return observations up to a week old. | Using one API does not guarantee one instrument/product. Validate optional parameters before adopting them; `anytime=1` was not tested. | XML guide, observation parameters |
| Gottvedur latest and XML observations; observed | Most selected locations do not supply a current condition icon/text even when numeric measurements exist. | Do not quietly turn forecast conditions into observed conditions. Missing condition is not exceptional weather. | `icon`/`W` field profiles |

## Forecasts

| Endpoint / status | Behaviour or trap | Consequence / proposed handling | Evidence |
| --- | --- | --- | --- |
| Gottvedur `/api/forecasts/highChart/`; observed | `nextDays` changes from one-hour to three/six-hour spacing and includes different model identifiers. | Respect each response's actual times/model; do not manufacture hourly resolution. | Forecast profiles (`ig`, `ecm-is`) |
| Gottvedur chart; open | Rain interval start/end and rate-versus-amount semantics at longer spacing are not established. No precipitation probability field was observed. | Do not multiply, divide or sum into daily rain until verified. Rain amount, cloud cover and weather icons do not establish probability. | Forecast fields/profiles; earlier review's interval question |
| Gottvedur chart; observed | Some future humidity values become null while temperature, wind and pressure remain present. | Missingness is per field and point; do not carry humidity forward or discard an otherwise useful forecast point. | Request 191706: 1474, November 15 09:00, `ecm-is`, humidity null |
| Gottvedur chart; open | No equivalent of XML's analysis timestamp has been established in the payload. | Fetch time, changing horizon and ETag are not model issue time. Do not fabricate forecast-run freshness. | Forecast profiles: zero extracted issue times; raw chart structure |
| Gottvedur chart; observed | `today`/`nextDays` repeat identical points; values can change at the same model/time in later replies. | Deduplicate only identical rows; model/time is not an immutable run key. | Requests 47/244, [7A evidence](FORECAST_CONTRACT.md) |
| Gottvedur chart; observed | The future hourly horizon can shrink to 46 points while old elapsed rows remain in the response. | Remove past rows; do not promise a fixed three-day horizon or infer model age from the first row. | Request 75087, [complete fixture and final review](FORECAST_HORIZON.md) |
| Forecast cache; synthetic reproduced defect | A later non-hourly model revision could renew unchanged hourly content. | Only publishable hourly changes now renew its content lease; check time remains separate. | `test_forecast.py` and HTTP-to-HA `test_forecast_runtime.py`; not an observed archive expiry failure |
| Post-launch chart `/api/forecasts/highChart/`; observed | HTTP 200 replies trimmed elapsed points without revising any remaining hourly values for over four hours. | Keep check time separate from substantive change; expiry is a local policy, not evidence of model-run age or a failed HTTP request. | 1474, new campaign requests 3292/6591/6780; [expiry and recovery](CORE_READINESS.md#post-launch-replay) |
| Gottvedur chart; observed | Wind direction can be -99 alongside wind speed 0. | Unknown bearing; do not wrap to 261 degrees or use north. | Request 23765, 6222, November 6 15:00 |
| Gottvedur station page; observed, not yet an audited endpoint | Embedded daily summaries group midnight under the preceding date and can contain only remaining points of a day. | Do not assume complete-day highs/lows/totals; locate and audit the source before admission. | [November 14 page excerpt](../tests/fixtures/forecast-page-evidence.json) |
| Gottvedur `/api/forecasts/forecastStations/`; observed | `hourlyForecasts` has one/two/three-hour gaps; `nextDaysForecasts` has sparse points with gaps of 13-36 hours. | Names do not promise hourly completeness or ready-made daily high/low/rain summaries. | Forecast profiles |
| XML `type=forec`; observed | Points have one/three/six-hour steps and occasional twelve-hour steps. Default fields lack the richer chart's precipitation, humidity and pressure. | No interpolation or silent cross-source filling. Optional XML parameters need separate testing before declaring universal lack of support. | Forecast/field profiles |
| XML forecast `W` versus Gottvedur forecast `icon`; observed | XML clear-sky text does not distinguish day/night; Gottvedur icons do. The captured vocabulary is not a complete enum contract. | Explicit supported mappings; unresolved codes stay unknown. XML clear-sky fallback needs verified location/time solar logic, never fixed clock hours. | Observed-code profiles and XML guide |

## HTTP, caching and alerts

| Endpoint / status | Behaviour or trap | Consequence / proposed handling | Evidence |
| --- | --- | --- | --- |
| Sampled services; observed | Transport failures and 502/503 occur. No 429 or 403 was seen in this snapshot. | Backoff and recovery are needed; lack of observed throttling is not permission for unlimited requests or proof that a 503 is throttling. | Audit: 14 transport failures, six 502 and three 503 |
| Gottvedur individual/chart/detail; observed | Cache lifetimes are 10/30 seconds with ETags, but underlying measurements can be old. | HTTP cache lifetime is not observation lifetime or a recommended polling rate. | Cache profiles |
| Gottvedur batch/map; observed | `no-store` and ETags appear together. | Honour HTTP directives; do not infer working conditional caching merely from an ETag. | Cache profiles; 304 handling remains untested |
| Official JSON/XML; observed | No cache lifetime or ETag was present in the sampled weather responses. No Age header was seen in the reviewed cache profiles. | Absence of headers does not prove absence of server caching. Use source measurement time for age. | Cache profiles |
| CAP active index; observed | Quiet periods return HTTP 204, active periods HTTP 200; transport errors also occur. | Empty successful check is not a fetch failure. Failure must not be presented as a confirmed absence of warnings. | CAP profile: 2,699 HTTP 204, 318 HTTP 200, one transport failure |
| CAP history/full JSON/XML; observed and open | Captures include 21 Alert and 24 Update versions, all Actual; no Cancel/Test/Exercise examples. References can lead to predecessors older than the initial history window. | Preserve version identity and references. Disappearance is not proof of cancellation. Full lifecycle/geographic behaviour remains unvalidated, not a known provider defect. | CAP profile and archived messages |

## Concrete requests and responses

**How to reproduce/read these examples:** GET request links below are usable
URLs. For readability, station filters are narrowed to the station discussed;
many original calls selected multiple stations. POST examples likewise show a
reduced station list. These are examples of how to query the product, not claims
that the reduced request was the exact archived call. A current `latest` call
will return different data and may not reproduce a transient anomaly.

Response fragments below select original fields/records, with values unchanged;
they are **not full responses**. Where multiple records are shown, arrows describe
their sequence and are not JSON. Capture times are UTC and rounded to seconds;
source timestamp strings retain their original lack of offset. Request IDs map
to the immutable local snapshot. For E1-E11, the existing
[captured fixtures](../tests/fixtures/review_cases.json) preserve the full original
request URL, receipt time and original response hash, except the metadata-only E6
definitions are also available in the archived parameter profiles.

| Example / issue | Example request | Captured response excerpt | Capture provenance |
| --- | --- | --- | --- |
| E1: field arrives late | GET [ten-minute 3470](https://api.vedur.is/weather/observations/aws/10min/latest?parameters=all&station_id=3470) | First: `{"station":3470,"time":"2026-11-02T00:30:00","t":null,"f":5.92}`. Later: `{"station":3470,"time":"2026-11-02T00:30:00","t":10.1,"f":5.92}`. | November 2, 00:33:27 -> 00:38:27; requests 1202 -> 1242 |
| E2: unfinished future-labelled hour | GET [hourly 1474](https://api.vedur.is/weather/observations/aws/hour/latest?parameters=all&station_id=1474) | `{"time":"2026-11-08T21:00:00","t":5.0,"count_measurements":1}` -> `{"time":"2026-11-08T21:00:00","t":4.9,"count_measurements":2}`. Both received before 21:00. | November 8, 20:18:29 -> 20:28:30; 125479 -> 125572 |
| E3: not interchangeable gusts | GET [ten-minute 1474](https://api.vedur.is/weather/observations/aws/10min/latest?parameters=all&station_id=1474), [hourly 1474](https://api.vedur.is/weather/observations/aws/hour/latest?parameters=all&station_id=1474), [Gottvedur 1474](https://www.gottvedur.is/api/observations/latest/?stationId=1474) | Same source time `2026-11-06T20:00:00`: ten-minute `{"fg":0.8}`, hourly `{"fg":1.4}`, Gottvedur `{"maxWindGust":1.4}`. | 88575, 88622, 88725; definition differs by period |
| E4: missing rain versus a gauge counter | GET [ten-minute 1474](https://api.vedur.is/weather/observations/aws/10min/latest?parameters=all&station_id=1474) | `{"time":"2026-11-06T20:00:00","r":null,"r_raw":361.83}`. The 361.83 is not current rain intensity. | 88575 |
| E5: different pressure reference levels | Same ten-minute request as E4 | `{"ps":1015.2,"p":1020.04}`. Same hPa unit, different reference levels. | 88575; product definitions in parameter profiles |
| E6: the field definition matters | GET [ten-minute definitions](https://api.vedur.is/weather/parameters?url=/observations/aws/10min/latest&locale=en) | `{"t":"Air temperature (1-min average), \u00b0C","fg":"Wind gust (highest 3-sec value over 10 min), m/s"}` | Definitions request 108; original fixture request 182750 contains these same definitions |
| E7: implausible raw timestamp and numeric strings | GET [raw 34326](https://api.vedur.is/weather/observations/aws/raw/10min/latest?parameters=all&station_id=34326) | `{"station":34326,"time":"2140-01-01T11:30:00","f":"1.271","t":null}` | November 8, 20:43:33; 125764 |
| E8: HTTP success, application no-data | GET [Gottvedur 3470](https://www.gottvedur.is/api/observations/latest/?stationId=3470) | HTTP **200**, body `{"title":"Not Found","status":404,"detail":"No observations found for station","Context":{"stationId":3470}}` | November 12, 10:46:02; 191732 |
| E9: HTTP success, application failure | POST `https://www.gottvedur.is/api/forecasts/forecastStations/`, JSON `{"ids":[3470]}` (reduced example) | HTTP **200**, body `{"status":500,"detail":"Multiple errors encountered"}`. Nested error mentions `"Forecast not found for station"` and station 3470. This was the **forecast batch**, not the observation endpoint. | November 10, 13:32:15; 157080; original request selected 40 IDs |
| E10: null versus batch zero | GET [individual 31475](https://www.gottvedur.is/api/observations/latest/?stationId=31475); POST `https://www.gottvedur.is/api/observations/observationStations/`, JSON `{"ids":[31475]}` | Individual `{"station":31475,"observationTime":"2026-11-06T20:00:00","precipitation":null}`; batch `{"stationId":31475,"lastObservationTime":"2026-11-06T20:00:00","precipitation":0}`. | November 6, 20:19:20 and 21:17:22; 88739/89482. Not simultaneous fetches; do not infer the cause of the disagreement. |
| E11: coded fields and midnight | GET [SYNOP 1](https://api.vedur.is/weather/observations/synop/latest?parameters=all&station_id=1) | `{"time":"2026-11-02T00:00:00","day":1,"hour":24,"v":65,"v_txt_en":"15 km","n":8,"n_txt_en":"8 oktas, Overcast"}` | November 2, 00:03:35; 879; Gottvedur 906 also has visibility 65/cloudCover 8 |
| E12: invalid XML with a timestamp | GET [XML observations 2693](https://xmlweather.vedur.is/?op_w=xml&type=obs&lang=en&view=xml&ids=2693) | `<station id="2693" valid="0"><time>2026-11-08 20:00:00</time><err>Data not accessible at the moment</err><T /></station>` (other elements omitted) | November 8, 20:43:42; 125767; `xml_placeholder` fixture |
| E13: humidity above 100 | GET [Gottvedur 6975](https://www.gottvedur.is/api/observations/latest/?stationId=6975) | `{"station":6975,"observationTime":"2026-11-08T23:00:00","temperature":-3.2,"humidity":109,"icon":null}` | November 8, 23:14:14; 127712; raw body SHA-256 `efd3380a1a9ac85e8ba9bcf2f80eec8b81bc8275d8b8c548df4c21366a3d7706` |
| E14: partial forecast point | GET [Gottvedur chart 1474](https://www.gottvedur.is/api/forecasts/highChart/?stationId=1474) | One `nextDays` point: `{"model":"ecm-is","time":"2026-11-15T09:00:00","icon":"ClearSkyNight","temperature":-9,"windSpeed":3,"windDirection":108,"precipitation":0,"humidity":null,"pressure":1008,"dewPoint":-16}` | November 12, 10:45:02; 191706; raw body SHA-256 `d88f154f6f64a9229b1426539d88c4dbfb04d3d83f9850f99e2e698856c5c9dd` |
| E15: hourly forecast with missing hours | POST `https://www.gottvedur.is/api/forecasts/forecastStations/`, JSON `{"ids":[1]}` | Selected `hourlyForecasts` point times: `2026-11-12T10:00:00`, `2026-11-12T12:00:00`, `2026-11-12T15:00:00`. Those are actual times, not an hourly sequence. | November 12, 10:47:12; 191763 |
| E16: shared station identity fields | GET [official catalogue](https://api.vedur.is/weather/stations) | Two records: `{"station":1,"name":"Reykjav\u00edk","type":"sk","wigos":"0-20000-0-04030"}` and `{"station":1470,"name":"Reykjav\u00edk","type":"sj","wigos":"0-20000-0-04030"}` | 105; raw body SHA-256 `2bc3485b9a39f1b4ec16ab39f844dc8ad951a1ea2ac2b688632894501f39d88e` |
| E17: missing raw-field dictionary | GET [raw parameter definitions](https://api.vedur.is/weather/parameters?url=/observations/aws/raw/10min/latest&locale=en) | HTTP **422**, body `{"detail":[{"type":"enum","loc":["query","url"],"input":"/observations/aws/raw/10min/latest"}]}` (message/context omitted). | November 1, 23:02:39; 112 |
| E18: empty alerts versus a real warning | GET [CAP active weather alerts](https://api.vedur.is/cap/capbroker/active/category/Met) | Earlier HTTP **204**, **empty body**, not `[]`. Later HTTP **200**: `[{"identifier":"is-IMO-d5df9c24-2143-4228-a31c-648f8b8126a5","sender":"IMO-Icelandic_Met_Office","sent":"2026-11-10T16:34:04-00:00"}]`. | 328 and 159411; latter received November 10, 16:34:54 |
| E19: HTTP cache lifetime is not measurement age | GET [Gottvedur 6975](https://www.gottvedur.is/api/observations/latest/?stationId=6975) | Header `cache-control: public, max-age=30, s-maxage=30`; received at 23:14:14 but body `observationTime` is 23:00. | Same response as E13, 127712 |
| E20: ETag with no-store | POST observation batch as in E10 | Headers `cache-control: no-store` and `etag: "uvhelwjkdh5v0"` on the same response. | 89482 |
| E21: late history | GET [ten-minute history 2693, November 5](https://api.vedur.is/weather/observations/aws/10min?station_id=2693&parameters=all&day_from=2026-11-05&day_to=2026-11-05) | `{"station":2693,"time":"2026-11-05T00:00:00","t":5.51,"created_time":"2026-11-06T11:30:38.325870"}` | Separate November 8 history probe; original wire-body SHA-256 `684bfcc0c6977b1781a0ea5c5461e257959cac236ad773c98a1cbd3032c29dca` |

For example, a current read-only check with headers is:

```sh
curl --fail-with-body --show-error --include \
  'https://www.gottvedur.is/api/observations/latest/?stationId=6975'
```

This intentionally does not claim that `--fail-with-body` detects the HTTP-200
application errors above. Read the JSON status too. No repeated polling is needed
to inspect the saved examples. POST forecast/observation requests are data queries;
they require `Content-Type: application/json` and the JSON `ids` body shown above.

These examples substantiate particular cases, not a general guarantee or a
universal bug. The numeric/cadence/coverage claims in the earlier tables are
aggregates across many captures and retain their profile references. Open
questions and untested endpoints deliberately have no fabricated example.

## Our collection limitations, not provider bugs

- **Sampling delay:** five-minute polling bounds when we first saw data; it does
  not reveal an exact publication second. Receipt time is not measurement time.
- **Early backoff mistake:** before November 2 11:30 UTC our collector treated
  Gottvedur no-data errors too harshly and undersampled affected jobs.
- **Precipitation blind spot:** polling a previous hour just after the hour could
  miss the final reading; the collector then moved on. This cannot prove that
  the final reading never arrived upstream.
- **Retrospective joins:** rain comparisons can combine revisions captured at
  different times. Agreement does not prove simultaneous real-time availability.
- **Naive timestamps:** the reports assume UTC for offset-free times. The later
  [source study](SOURCE_STRATEGY.md#timezone-evidence-and-remaining-contract-questions)
  adds IMO's UTC observation convention, but not a field-specific schema timezone
  declaration or precise averaging-period alignment.
- **Coverage:** no year-round evidence, full condition-code vocabulary, complete
  alert lifecycle, conditional-GET behaviour, general historical retention/range
  contract, or exhaustive undocumented-endpoint discovery has been established.

Historical AWS aggregates/ranges, radiosonde, EDR/RODEO, XML text/model-information
and optional modes, plus CAP RSS/geographic/Meteoalarm alternatives have no general
"works correctly" verdict. Their individual dispositions remain in the product
catalogue; untested is not the same as bug-free or unsupported.

## Core validation disposition

Updated November 17. This groups the register above by the boundary that prevents
incorrect HA values. **Excluded** is a deliberate lack of support, not a tested
implementation. Captured examples do not cover every combination; synthetic tests
exercise faults not seen in the selected product. UI work is deferred while these
core boundaries are expanded and reviewed.

| Known trap(s) | Current protection / explicit gap | Validation or next evidence |
| --- | --- | --- |
| Aliases, duplicate names/WIGOS, metadata-active versus available | Key by product/station ID; validated metadata, live field age; eight reviewed observation stations only | `test_temperature_runtime.py`, `test_source_study.py`, [admission parity evidence](STATION_ADMISSION.md); further admissions need equivalent checks |
| Catalogue churn, virtual/staffed/automatic ambiguity | No automatic catalogue-wide admission or alias merging | `PRODUCTS.md`; no claim that catalogue type resolves instrument provenance |
| Null, absent fields/stations, late same-time fields, numeric revisions and withdrawals | Independent field states; reparse contents; preserve time; same-time null removes that sample | `test_observation_coverage.py`, `test_temperature_runtime.py`; [full-campaign replay](OBSERVATION_COVERAGE.md) |
| Fresh fetch of stale data, outages, mixed cadence | Hard measurement-age expiry independent of fetches; no adaptive extension during outage | Full-campaign replay; 30/60-minute station admission still deferred |
| Backfill, future timestamps, ordering and clock correction | Reject out-of-order and >120-second future rows; small skew cannot extend life; expiry cannot be undone by clock rewind | `test_temperature_runtime.py`; selected processed replay had no future/out-of-order rows, so those fault tests remain synthetic |
| Evolving future-labelled hourly aggregates, raw 2140 dates, raw strings, raw cloud timing | These products are not current-observation sources in the rewrite | `test_audit.py`, `PRODUCTS.md`; do not infer compatibility from shared field names |
| Per-product averaging/gust periods; p versus ps | Explicit ten-minute product contracts and separate pressure sensors; no cross-product field fill | `test_temperature_runtime.py`, wind/pressure contract studies |
| Humidity >100, dew point above temperature, gust below mean, ambiguous zero/Calm bearing | Reject out-of-domain humidity; flag specified relationships without recalculating; require same-row usable wind for bearing | `test_temperature_runtime.py`, moisture/wind studies; archive and synthetic cases distinguished |
| Null corrected rain, counter decreases, detail gaps/late finalisation, old zeros, same-time revisions, individual null versus batch zero | Observed rain deliberately absent; no counter conversion, zero filling or retrospective join | `test_observed_precipitation.py`, `test_observed_precipitation_final.py`; [final review](OBSERVED_PRECIPITATION_FINAL.md) retains targeted wet/finalisation evidence gap |
| Coded visibility/cloud cover, date hour=24 | Do not expose unvalidated coded fields; admitted observations use ISO time, not component reconstruction | `test_audit.py`, `PRODUCTS.md`; these products remain excluded |
| Gottvedur HTTP-200 application errors, batch/individual differences | No observation fallback to Gottvedur; forecast transport validates selected chart envelope | `test_forecast_runtime.py`, `test_audit.py`; batch observation/forecast support not implied |
| XML valid=0/omission, mixed manual/automatic, anytime age, absent observed condition | XML observations/forecasts are not runtime fallbacks; no invented observed condition | `test_audit.py`, `SOURCE_STRATEGY.md`; new products need separate validation |
| Forecast overlap/revisions, missing fields, sentinel bearing, icon vocabulary | Product-specific parser, exact mappings, unknown remains unknown; no filling from other models/sources | `test_forecast.py`, `test_forecast_runtime.py`; incomplete real-world vocabulary remains explicit |
| Forecast 1/3/6-hour steps, longer rain periods, partial daily summaries, no probability | Only verified contiguous hourly prefix/amounts exposed; no resampling, daily totals or probability | `test_forecast_precipitation.py`, `test_forecast_horizon.py`, [full campaign](FORECAST_HORIZON.md); longer-period presentation remains explicitly deferred |
| No forecast issue time; HTTP caches not measurement/model age | Separate check/content freshness, no invented run time or renewed measurement timestamp | `test_forecast.py`, `test_forecast_runtime.py`, `test_temperature_runtime.py`; exact upstream run age remains unknowable from this payload |
| CAP 204 versus failure, updates/references, missing predecessors, no real Cancel/Test captures | Countrywide lifecycle/expiry and explicit failed-check state; geography/notifications excluded | `test_cap.py`, `test_cap_runtime.py`; Cancel/Test/Exercise coverage is synthetic, not claimed archive evidence |
| Collection backoff/gaps, sampling lag, naive timestamps, retrospective look-ahead | Preserve receipt order and UTC evidence, distinguish collection from provider gaps | `test_collector.py`, `test_audit.py`, observed-rain study; no exact publication-second or year-round coverage claims |

## Evidence references

- [Captured examples](../tests/fixtures/review_cases.json) and
  [regression tests](../tests/test_audit.py) cover many named request examples.
- [Temperature inventory](temperature-inventory.csv), [audit review](REVIEW.md)
  and [product contracts](PRODUCTS.md) explain accounting and interpretation.
- Other named profiles live locally under
  `../vedur-api-research/analysis/2026-11-12-review/profiles/`; the associated
  snapshot and `../vedur-api-research/data/` retain request metadata and raw bodies.
  November 8 history probes remain under `analysis/2026-11-08/history-probes/` in
  that research archive. Request IDs in this register refer to the main snapshot
  unless explicitly described as separate history probes.
- Provider definitions: [weather schema](https://api.vedur.is/weather/openapi.json),
  [CAP schema](https://api.vedur.is/cap/openapi.json),
  [XML guide](https://www.vedur.is/media/vedurstofan/XMLthjonusta.pdf).

Data originates from the Icelandic Meteorological Office. This is an independent,
unofficial analysis, not an endorsement or certification of measurement accuracy.
