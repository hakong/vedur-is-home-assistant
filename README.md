# Vedur: observation-first rebuild

This research branch rebuilds `vedur_is` with separate measured sensors and
hourly forecast-only weather entities, optional Home/person/tracker locations,
separate observed-condition sensors, and countrywide CAP weather alerts.
Coverage is limited to reviewed stations.
Add **Measured precipitation** for Garðabær Urriðaholt, Akureyri -
Krossanesbraut, or Bakkagerði. The sensor reports millimeters for one
completed hour and shows the interval; it is not a rain rate. An incomplete
hour is not reported as dry. This is a fixed-station product, separate from
both location-following weather and forecast rain.

The rewrite is a fresh install. Remove the old Vedur integration entry before
setting up the new one. There is no automatic migration. See
[release readiness](research/RELEASE_READINESS.md).
The [side-by-side comparison](research/PARALLEL_TRIAL.md) uses a separate
local package and does not install the rewrite over the old domain.

This is an independent, unofficial project. It is not created, maintained,
approved, or endorsed by the Icelandic Meteorological Office (IMO), and is not
affiliated with that organisation. Provider names identify data sources only.
Weather data and trademarks remain subject to their owners' rights and terms.

The [milestone tracker](MILESTONES.md) summarises progress.
The [build plan](BUILD_PLAN.md) proposes the milestones and review gates for the
rebuild. The [research plan](research/README.md) describes the collection and its goals.
