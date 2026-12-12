# Rebuild milestones

**Next gate:** replay the mixed-cadence stations and validate official hourly rain coverage before a stable release. The rewrite is opt-in. [Plan](BUILD_PLAN.md) · [Trial results](research/PARALLEL_TRIAL.md#december-4-to-11-station-comparison)

| # | Milestone | Status / evidence |
| --- | --- | --- |
| 1 | Audit APIs and old bugs | Done: [review](research/REVIEW.md), [quirks](research/API_QUIRKS.md) |
| 2 | Classify products and coverage | Done for reviewed scope: [coverage](research/OBSERVATION_COVERAGE.md), [cutover](research/WEBSITE_LAUNCH.md) |
| 3 | Choose sources and selection rules | Done: [no silent field filling](research/SOURCE_STRATEGY.md) |
| 4 | Define HA units, states and expiry | Done for admitted products: [temperature design](research/HA_PRESENTATION.md) |
| 5 | Prove one end-to-end feature | Done: [1474 temperature](research/TEMPERATURE_PILOT.md) |
| 6 | Add validated observations | Done for [admitted stations](research/STATION_ADMISSION.md) and [staffed conditions](research/CORE_READINESS.md#synop-observed-conditions) |
| 7 | Validate forecasts and measured rain | Done for bounded scope: [forecast horizon](research/FORECAST_HORIZON.md), [rain](research/RAIN_COMPARISON.md#november-27-station-admission) |
| 8 | Add moving locations and alerts | Done: [location tests](research/LOCATION_POLICY.md#8c-bounded-acceptance-review), [live CAP](research/CAP_PILOT.md#november-24-25-wind-warnings) |
| 9 | Validate a fresh-install release | In progress: RC6 trial reviewed; RC7 remains a fresh-install pre-release. [Release gates](research/RELEASE_READINESS.md) |
