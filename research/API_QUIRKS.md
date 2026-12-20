# API Quirks: What Can Mislead You

| Looks like | Actually means | What HA does |
| --- | --- | --- |
| Active station or map pin | Catalogue membership, not a guarantee that every product reports | Check the selected product. Don't veto a fixed site only because a marker disappears. |
| Same name, WIGOS, or location | May still be different instruments or a virtual forecast point | Keep product and identity. Use the provider's site route for rain and report the returned instrument. |
| New fetch, old timestamp | Same reading, backfill, or a stale upstream row | Keep source time and original expiry. |
| Same timestamp, new fields | Late values, corrections, or explicit withdrawals | Re-evaluate each field. Never let a correction freshen the clock. |
| Station row with nulls, or station omitted | Missing readings, not calm, dry, or a transport outage | Retain briefly where applicable, then expire. Don't fill from another station. |
| 10/30/60-minute source steps | Different reporting behavior, sometimes interrupted by outages | Learn slower cadence only from repeated regular distinct samples; cap expiry. |
| Hourly label even before the hour ends | Provisional aggregate, not a completed observation | Don't substitute for AWS ten-minute measurements. |
| Same units or similar field names | Period or reference level can differ | Separate ten-minute vs hourly gusts and station vs sea-level pressure. |
| `r_raw` is numeric | Gauge counter, not precipitation amount or intensity | Use completed detail windows; never convert counters by guessing. |
| Website latest and batch both say precipitation | Not equivalent; individual null vs batch zero observed | Don't zero-fill or substitute batch values. |
| Recent website weather icon | May reuse an older staffed report | Use original SYNOP time for observations; label any forecast icon separately. |
| 101% humidity, negative sentinel, or `Calm` with nonzero wind | A value may be out of domain or ambiguous | Reject that field, retain other valid ones. |
| Integer visibility or cloud cover | Could be a WMO code or oktas | Don't copy to km or percent. |
| HTTP 200 | May carry application-level 404/500 | Validate the body, not only status. |
| HTTP 502/503, reset, timeout, or TLS error | Failure, not evidence of rate limiting or confirmed absence | Back off, honor retry hints, expire bounded caches. Never bypass TLS verification. |
| Cache header, ETag or repeated body | HTTP caching is not measurement age or forecast issuance | Use the product's source time; parse new responses. |
| XML station present | Can still be marked `valid=0`, empty, or older than the label suggests | No runtime XML fallback. |
| Chart point repeats in two lists | Overlap, not necessarily two valid points | Deduplicate identical rows; diagnose conflicts. |
| Chart labeled hourly | Can later step three or six hours | Preserve timestamps; no interpolation or implicit rain periods. |
| High humidity or rainy icon | No forecast rain probability is supplied | Don't infer a percentage or change the provider icon. |
| CAP HTTP 204 or disappeared alert | Valid empty index or no longer listed, not a failed feed or proven cancellation | Separate empty versus error; honor full message times and Update/Cancel references. |

## Concrete Requests and Responses

Excerpts are archived, not new live checks. AWS paths below use `api.vedur.is/weather`; website captures used the former Gottveður host before the [move to `www.vedur.is`](WEBSITE_LAUNCH.md).

| Request | Response excerpt | Archive ID |
| --- | --- | --- |
| [AWS 10 min, 3470](https://api.vedur.is/weather/observations/aws/10min/latest?parameters=all&station_id=3470) | At Nov 2 00:30: `t:null → 10.1`, `f:5.92` unchanged | 1202 → 1242 |
| [AWS hourly, 1474](https://api.vedur.is/weather/observations/aws/hour/latest?parameters=all&station_id=1474) | Same `21:00` time before 21:00, `t:5.0 → 4.9`, `count_measurements:1 → 2` | 125479 → 125572 |
| [AWS 10 min, 1474](https://api.vedur.is/weather/observations/aws/10min/latest?parameters=all&station_id=1474) at 20:00 | `r:null, r_raw:361.83, ps:1015.2, p:1020.04, fg:0.8`; official hour and website gust both `1.4` | 88575 / 88622 / 88725 |
| [AWS 10 min field definitions](https://api.vedur.is/weather/parameters?url=/observations/aws/10min/latest&locale=en) | `t`: 1-minute average, °C; `fg`: highest 3-second value in 10 minutes, m/s | 108 |
| [AWS history, 2693](https://api.vedur.is/weather/observations/aws/10min?station_id=2693&parameters=all&day_from=2026-11-05&day_to=2026-11-05) | Measurement `2026-11-05T00:00:00`, created `2026-11-06T11:30:38.325870` | Nov 8 history probe |
| [AWS raw, 34326](https://api.vedur.is/weather/observations/aws/raw/10min/latest?parameters=all&station_id=34326) | `{"time":"2140-01-01T11:30:00","f":"1.271","t":null}` | 125764 |
| [Raw field metadata](https://api.vedur.is/weather/parameters?url=/observations/aws/raw/10min/latest&locale=en) | HTTP 422, `type:"enum"` for raw route | 112 |
| [Website latest, 3470](https://www.vedur.is/api/observations/latest/?stationId=3470) | HTTP 200, `{"status":404,"detail":"No observations found for station"}` | 191732 |
| Website forecast batch, POST `/api/forecasts/forecastStations/` with `{"ids":[3470]}` (reduced) | Original HTTP 200, `{"status":500,"detail":"Multiple errors encountered"}`; nested forecast not found for 3470 | 157080 |
| Website GET latest vs POST `/api/observations/observationStations/`, 31475 | Same observation time, individual `precipitation:null`, batch `0`; fetched separately | 88739 / 89482 |
| Same website observation batch reply | Both `cache-control:no-store` and `etag:"uvhelwjkdh5v0"` | 89482 |
| [SYNOP latest, 1](https://api.vedur.is/weather/observations/synop/latest?parameters=all&station_id=1) | `time:"2026-11-02T00:00:00", day:1, hour:24, v:65, v_txt_en:"15 km", n:8` | 879 |
| [XML observations, 2693](https://xmlweather.vedur.is/?op_w=xml&type=obs&lang=en&view=xml&ids=2693) | `<station id="2693" valid="0">…<T /></station>` despite a timestamp | 125767 |
| [Website latest, 6975](https://www.vedur.is/api/observations/latest/?stationId=6975) | `humidity:109, icon:null`; 30-second HTTP cache, reading already 14 min old | 127712 |
| [Website chart, 1474](https://www.vedur.is/api/forecasts/highChart/?stationId=1474) | `model:"ecm-is", icon:"ClearSkyNight", temperature:-9, humidity:null` | 191706 |
| Website forecast batch, POST `{"ids":[1]}` | `hourlyForecasts` points at 10:00, 12:00, 15:00 | 191763 |
| [Official station catalogue](https://api.vedur.is/weather/stations) | Reykjavík 1 (`sk`) and 1470 (`sj`) both list WIGOS `0-20000-0-04030` | 105 |
| [CAP active, Met](https://api.vedur.is/cap/capbroker/active/category/Met) | HTTP 204 with empty body on one check; HTTP 200 array of message identities on another | 328 / 159411 |

## Core Validation Disposition

- **Replay the archive:** [AWS field and time checks](OBSERVATION_COVERAGE.md), [forecast responses](FORECAST_HORIZON.md), [wet and incomplete windows](OBSERVED_PRECIPITATION_FINAL.md), [CAP transitions](https://github.com/hakong/vedur-is-home-assistant/blob/v0.2.1/research/CAP_PILOT.md).
- **Inject faults explicitly:** clock rollback, malformed replies, timeouts, and CAP Cancel/Test/Exercise are not claimed as captured cases. [Fixture provenance](../tests/fixtures/README.md).
- **Keep collection effects separate:** first receipt only bounds release time. Backoff gaps, a late sixth rain reading, and joining with newer files can mislead. No claim of exact publication seconds or year-round completeness.
- **Open contract gaps:** no model issue time or forecast rain probability in reviewed chart replies, no validated 3/6-hour chart rain periods, and no universally available real-time observed condition.
