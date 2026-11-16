# Rebuild milestones

Updated: 2026-11-16. Numbers follow [BUILD_PLAN.md](BUILD_PLAN.md).
Done means the documented, bounded scope is complete, not production readiness.

| # | Description | Status | Result / next work |
| --- | --- | --- | --- |
| 1 | Audit collected API evidence and known bugs | Done | [Capture integrity, quirks and evidence gaps](research/REVIEW.md) |
| 2 | Classify APIs, stations and measurement meanings | Done: initial scope | [Product catalogue and temperature contract](research/PRODUCTS.md); other field contracts deferred |
| 3 | Compare sources and dynamic-location feasibility | Done: study | [Separate products; no silent field filling](research/SOURCE_STRATEGY.md) |
| 4 | Define HA entities, units and freshness behaviour | Done: temperature | [Temperature, observation time and status design](research/HA_PRESENTATION.md) |
| 5 | Build and test one end-to-end feature | Done: isolated pilot | [Station 1474 temperature in HA; 122 tests passed](research/TEMPERATURE_PILOT.md) |
| 6 | Expand validated basic observations | Done: four-station pilot | [Eight fields, three providers, archived replay and 205 tests](research/BASIC_OBSERVATIONS.md); slower stations and statistics explicitly deferred |
| 7 | Validate forecasts and precipitation separately | Done: bounded hourly forecast pilot | [HA forecast actions, expiry, units and 291 tests](research/FORECAST_PILOT.md); observed rain, longer intervals/daily/probability explicitly deferred |
| 8 | Add dynamic locations and CAP alerts | Done: bounded backend pilot | [Location acceptance and lifecycle fixes](research/LOCATION_POLICY.md#8c-bounded-acceptance-review); countrywide CAP; broader stations/geographic alerts deferred |
| 9 | Validate release scope and migration | In progress: audit and stock-card browser checks done | [Release gates and browser findings](research/RELEASE_READINESS.md); next: setup/reconfigure UI, then approved sustained pilot and migration review |

Production remains unchanged. Update this table with each completed work package;
keep detailed evidence and limitations in the linked reports.
