# Rebuild milestones

Updated: 2026-11-22. Numbers follow [BUILD_PLAN.md](BUILD_PLAN.md).
Done means the documented, bounded scope is complete, not production readiness.

| # | Description | Status | Result / next work |
| --- | --- | --- | --- |
| 1 | Audit collected API evidence and known bugs | Done | [Capture integrity, quirks and evidence gaps](research/REVIEW.md) |
| 2 | Classify APIs, stations and measurement meanings | Eight stations reviewed; post-launch checks complete | [Final-campaign classification](research/OBSERVATION_COVERAGE.md), [station admission](research/STATION_ADMISSION.md), [API cutover and four-week follow-up](research/WEBSITE_LAUNCH.md) |
| 3 | Compare sources and dynamic-location feasibility | Done: study | [Separate products; no silent field filling](research/SOURCE_STRATEGY.md) |
| 4 | Define HA entities, units and freshness behaviour | Done: temperature | [Temperature, observation time and status design](research/HA_PRESENTATION.md) |
| 5 | Build and test one end-to-end feature | Done: isolated pilot | [Station 1474 temperature in HA; 122 tests passed](research/TEMPERATURE_PILOT.md) |
| 6 | Expand validated basic observations | Eight-station runtime; 36-station replay complete | [Four additional stations, sparse fields, independent forecast admission and location regressions](research/STATION_ADMISSION.md); expiry unchanged |
| 7 | Validate forecasts and precipitation separately | Full-campaign forecast and observed-rain reviews complete | [Hourly-content lease correction](research/FORECAST_HORIZON.md); [final rain evidence](research/OBSERVED_PRECIPITATION_FINAL.md) retains deferral; next core-readiness review |
| 8 | Add dynamic locations and CAP alerts | Done: bounded backend pilot | [Location acceptance and lifecycle fixes](research/LOCATION_POLICY.md#8c-bounded-acceptance-review); countrywide CAP; broader stations/geographic alerts deferred |
| 9 | Validate release scope and migration | Paused for core work | [Release gates and browser findings](research/RELEASE_READINESS.md); further UI deferred at user's request; pilot/migration still require approval |

Production remains unchanged. Update this table with each completed work package;
keep detailed evidence and limitations in the linked reports.
