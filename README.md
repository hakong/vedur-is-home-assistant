# Icelandic Met Office Weather for Home Assistant

Add a **Weather station** or choose **Home, person or device tracker**. Each
place has one weather entity for supported current measurements and hourly
forecasts, plus individual measurement sensors. Home and moving locations can
use different nearby stations for observations and forecasts; each source is
identified. Fixed places don't fill in missing measurements from other sites.
Provider records with the same name and coordinates within 100 metres can
appear together; each measurement or forecast still identifies its source.
For automatic location weather, a nearby station with a usable temperature is
preferred. Other measurements still come from that same station. Use
**Reconfigure** to change a person or tracker source without changing the
existing weather or sensor entity IDs.
**Iceland weather alerts** is a separate, optional countrywide feed.

Not all stations publish every value. If there's no usable observed condition,
Home Assistant can show **Unknown** even while measurements and forecasts are
available. A forecast icon is never used as an observed condition. At fixed
stations with measured precipitation, the sensor reports millimeters for one
completed hour, not a live rate. A missing interval is not zero. Forecast rain
is separate; daily and twice-daily summaries are not supplied.

Requires Home Assistant 2026.10 or later. This rewrite is a **fresh install**,
not a normal HACS upgrade: back up Home Assistant and remove the old Vedur entry
before installing and configuring this version. Old entries are not migrated,
and dashboard or automation references may need updating.

This is an independent, unofficial project. It is not created, maintained,
approved, or endorsed by the Icelandic Meteorological Office (IMO), and is not
affiliated with that organisation. Provider names identify data sources only.
The bundled artwork is not the IMO logo. The [code license](LICENSE) does not
cover upstream weather data or trademarks; see the [IMO website terms](https://en.vedur.is/about-imo/the-web/conditions).

[Release validation](research/RELEASE_READINESS.md) · [Milestones](MILESTONES.md)
