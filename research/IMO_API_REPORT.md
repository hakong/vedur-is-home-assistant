# Weather API findings for Veðurstofa Íslands

Checked November 23, 2026. Times are UTC. These examples concern responses from
the APIs, not the quality or reporting schedule of individual stations.

## `api.vedur.is`: official weather API

### 1. Five working routes returned the same HTML 404 within 13 seconds

On November 23, previously successful batch requests to the following routes
all returned HTTP `404` with `Content-Type: text/html; charset=utf-8` and the
same branded `404 Not Found` page:

| Received | Route under `/weather` | Capture ID |
| --- | --- | --- |
| 15:09:47 | `/observations/aws/10min/latest` | 14009 |
| 15:09:51 | `/observations/aws/hour/latest` | 14011 |
| 15:09:55 | `/observations/aws/raw/10min/latest` | 14013 |
| 15:09:58 | `/observations/aws/raw/cloud/1min/latest` | 14014 |
| 15:10:00 | `/observations/synop/latest` | 14015 |

Each query included the same 36 `station_id` values. The processed ten-minute
and hourly queries also used `parameters=all`. A recheck with the **exact same**
processed URLs later that afternoon returned `200 application/json` for both.
The capture shows the failure, not its cause or duration: our collector paused
these jobs after the `404`. Could you check what returned the HTML at that time?
A temporary service failure should be distinguishable from a missing route or
station with no data.

### 2. Raw ten-minute observations work, but the field descriptions are unavailable

Reproduced on November 23 against the [documented Weather API](https://api.vedur.is/weather/):

- [Raw latest data for station 1474](https://api.vedur.is/weather/observations/aws/raw/10min/latest?station_id=1474)
  returns HTTP `200` with a station record.
- [Field descriptions for that route](https://api.vedur.is/weather/parameters?url=%2Fobservations%2Faws%2Fraw%2F10min%2Flatest&locale=en)
  return HTTP `422`. The error says `url` must match a list of supported routes,
  but neither `/observations/aws/raw/10min` nor its `/latest` route is in the list.

This is a documentation gap even if the raw fields intentionally have no
universal definitions. Is there a field dictionary for this product, or could
the API docs say why it is excluded and where to find the definitions?

## `www.vedur.is/api`: website API, for the website team

### 3. Error responses are sent as HTTP 200

[Latest observation for station 3470](https://www.vedur.is/api/observations/latest/?stationId=3470)
still returned HTTP `200` on November 23, with this excerpt from the JSON body:

```json
{"title":"Not Found","status":404,"detail":"No observations found for station"}
```

An earlier capture on the pre-launch host also returned HTTP `200` from
`POST /api/forecasts/forecastStations/` with JSON `status: 500` and
`detail: "Multiple errors encountered"`. The nested error was a missing
forecast for station 3470. That capture is from November 10 at 13:32:15 (157080);
the forecast batch error has not been reproduced on the new host.

The issue isn't that a station has no reading. It's that the HTTP status says
success while the body says failure. The two statuses should agree for a
[problem-details response](https://www.rfc-editor.org/rfc/rfc9457.html#section-3.1.2).
For expected no-data cases, a documented empty success would also work.

Not reported as bugs: late or missing readings, manual corrections, station
reporting intervals, unconfirmed station aliases, and `r: null` where the
availability of a processed precipitation value isn't established. Capture IDs
above refer to the local archive, not server request IDs.
