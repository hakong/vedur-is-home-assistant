# Core readiness

November 22, 2026. Review scope: raw provider response through HA sensors,
forecast action and alert counts. The branch remains an isolated pilot.

| Product | Trace and evidence | Remaining boundary |
| --- | --- | --- |
| AWS basic measurements | Official 10-minute JSON -> independent field age and quality -> Celsius, percent, m/s, degrees, or hPa. [36-station replay](OBSERVATION_COVERAGE.md) covers omission, same-time changes, out-of-order replies and old data; [eight admitted stations](STATION_ADMISSION.md) have fixed and location HA coverage. | No long-term statistics or extra field admission. Pressure reference levels stay distinct; a good poll does not extend measurement age. |
| Forecast values and condition | Website chart -> exact original valid-time points -> hourly prefix. [Full archive](FORECAST_HORIZON.md) and [cutover capture](WEBSITE_LAUNCH.md) verify raw values, exact icon mapping and no fake observation. | No model issue time, daily output, probability, or inferred current conditions. One always-empty review station remains a forecast pilot case. |
| Forecast rain | Only verified preceding-hour mm from adjacent whole-hour IG points. Missing and gapped intervals are omitted; the verified zero is numeric. [Contract and wet examples](FORECAST_PRECIPITATION.md). | No multi-hour aggregation or permission to relabel as observed intensity. |
| Observed rain | [Final archive](OBSERVED_PRECIPITATION_FINAL.md) shows corrected nulls, counter decreases, old zeros and late values. The collector is gathering delayed-hour evidence. | Deferred; integration must not manufacture rain or no-rain from forecast, a raw counter or a later response. |
| Home, people, trackers | [Location policy](LOCATION_POLICY.md) validates movement, bounded fallback, overrides, shared requests and no per-field station borrowing. | Reviewed stations only; distance is not evidence of local meteorological accuracy. |
| CAP | Official active index plus identity-checked full JSON. [Pilot checks](CAP_PILOT.md) separate empty success from errors and preserve valid timing and language. | Countrywide; no alert delivery guarantees, location filter or persisted supersession after HA restarts. |

## Findings addressed

- Unchanged forecasts could gain a fresh content allowance after a partial
  reply, an unpublishable rain change, or a final-owner reload. The first two
  have synthetic model regressions; the last has an HTTP-to-HA reload regression.
  The full archive replay retains each station's original availability counts
  (45,979 available polls, 7,777 missing, four retained).
- A stale CAP index after reload could revive a captured superseded warning.
  A clock rollback followed by reload could also revive an expired warning.
  The HA process now remembers supersession and clock history without restoring
  alert counts on reload.
- The observation and CAP clients previously followed redirects. All runtime
  feeds now require a response from the requested endpoint and treat a redirect
  as an HTTP failure. Two synthetic loopback tests confirm that alternate JSON
  cannot replace a measurement or turn a failed CAP check into an all-clear.
  A redirect's explicit Retry-After is still respected.

## Release implications

Historical issue #4 is addressed for the pilot scope by separating rainfall
amount, period, and measurement/forecast meaning. Issue #5 is covered by exact
provider forecast symbols and no invented observed current icon. Issue #9 is
covered by distinct station/sea-level atmospheric-pressure sensors and native
units. Issue #2 still needs supported-HA-version and distribution checks;
the current suite is pinned to 2026.11.0. Historical branding and asset rights
remain release decisions.

The lifecycle fixes and existing tests pass together: 404 tests in isolated HA
2026.11.0. Captured provider cases and controlled failure/reload stimuli are
recorded separately; this is not a sustained live pilot.

Next: review capture-backed tests for absent, retained and stale diagnostics.
Then assess the bounded pilot and compatibility
gates in [release readiness](RELEASE_READINESS.md). UI work remains deferred.
