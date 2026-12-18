# Rebuild milestones

**Next gate:** replay the mixed-cadence stations and validate official hourly rain coverage before a stable release. The rewrite is opt-in. [Plan](BUILD_PLAN.md) · [Trial results](research/PARALLEL_TRIAL.md#december-4-to-11-station-comparison)

| # | Milestone | Status / evidence |
| --- | --- | --- |
| 1 | Audit APIs and old bugs | Done: [review](research/REVIEW.md), [quirks](research/API_QUIRKS.md) |
| 2 | Classify products and coverage | Done for reviewed scope: [coverage](research/OBSERVATION_COVERAGE.md), [cutover](research/WEBSITE_LAUNCH.md) |
| 3 | Choose sources and selection rules | Done: [no silent field filling](research/SOURCE_STRATEGY.md) |
| 4 | Define HA units, states and expiry | Done for admitted products: [temperature design](research/HA_PRESENTATION.md) |
| 5 | Prove one end-to-end feature | Done: [1474 temperature](research/TEMPERATURE_PILOT.md) |
| 6 | Add validated observations | [Automatic measurements](research/BASIC_OBSERVATIONS.md). Staffed conditions retired; icons use labeled forecasts. |
| 7 | Validate forecasts and measured rain | [Forecast horizon](research/FORECAST_HORIZON.md), [official hourly rain](research/RAIN_COMPARISON.md#source-decision-after-rc7) |
| 8 | Add moving locations and alerts | Done: [location tests](research/LOCATION_POLICY.md#8c-bounded-acceptance-review), [live CAP](research/CAP_PILOT.md#november-24-25-wind-warnings) |
| 9 | Validate a fresh-install release | In progress: verify official rain against Recorder and check slow stations across RC9 restarts. [Release gates](research/RELEASE_READINESS.md) |
