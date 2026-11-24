# Rebuild milestones

Updated: 2026-11-24. Numbers follow [BUILD_PLAN.md](BUILD_PLAN.md).
Done means the documented, bounded scope is complete, not production readiness.

| # | Description | Status | Result / next work |
| --- | --- | --- | --- |
| 1 | Audit collected API evidence and known bugs | Done | [Capture integrity, quirks and evidence gaps](research/REVIEW.md) |
| 2 | Classify APIs, stations and measurement meanings | Eight stations reviewed; post-launch checks complete | [Final-campaign classification](research/OBSERVATION_COVERAGE.md), [station admission](research/STATION_ADMISSION.md), [API cutover and four-week follow-up](research/WEBSITE_LAUNCH.md) |
| 3 | Compare sources and dynamic-location feasibility | Done: study | [Separate products; no silent field filling](research/SOURCE_STRATEGY.md) |
| 4 | Define HA entities, units and freshness behaviour | Done for pilot scope | [Initial temperature design](research/HA_PRESENTATION.md); extended in milestones 6–8, other fields deferred |
| 5 | Build and test one end-to-end feature | Done: isolated pilot | [Station 1474 temperature in HA; 122 tests passed](research/TEMPERATURE_PILOT.md) |
| 6 | Expand validated basic observations | Eight AWS stations and separate SYNOP conditions at three stations | [Station admission](research/STATION_ADMISSION.md); [SYNOP conditions](research/CORE_READINESS.md#synop-observed-conditions) |
| 7 | Validate forecasts and precipitation separately | Hourly forecast pressure added; forecast gusts out of scope | [Forecast field evidence](research/FORECAST_HORIZON.md#pressure-gust-and-condition-follow-up); [observed rain comparison](research/RAIN_COMPARISON.md) |
| 8 | Add dynamic locations and CAP alerts | Bounded backend validated; live alert follow-up pending | [Location acceptance](research/LOCATION_POLICY.md#8c-bounded-acceptance-review); [CAP warning replay](research/CAP_PILOT.md#november-24-25-wind-warnings); geographic alerts deferred |
| 9 | Validate fresh-install release | Live data, browser setup and offline rollback verified | [Release readiness](research/RELEASE_READINESS.md); no migration planned, distribution pending |

Production remains unchanged. Update this table with each completed work package;
keep detailed evidence and limitations in the linked reports.
