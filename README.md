# Icelandic Met Office Weather for Home Assistant

Choose **Home and people** to add weather for Home and existing people at once.
Add an individual person or tracker separately, or select several **Weather
stations** in one step. **Search for a place** and **Pick on a map** both lead to
the nearest stations, with distances and station owners where supplied.
Fixed stations also show the owner from the official catalogue under **Service
info**.
All selected places appear under one **Vedur.is Weather** service. To add more,
use **Add location** in its menu. Each place has its own device and weather
entity and can be removed separately. Home and moving locations can
use different nearby stations for observations and forecasts; each source is
identified. Fixed places don't fill in missing measurements from other sites.
Provider records with the same name and coordinates within 100 metres can
appear together; each measurement or forecast still identifies its source.
For automatic location weather, a nearby station with a usable temperature is
preferred. Other measurements still come from that same station. Use
**Reconfigure** to change a person or tracker source without changing the
existing weather or sensor entity IDs.
**Iceland weather alerts** is a separate, optional countrywide feed.

Readings that haven't changed keep their original measurement time. For stations
that consistently report less often, the integration can retain readings a little
longer after learning their reporting interval. The maximum age is 70 minutes;
stations without a verified cadence keep the 30-minute limit.

The weather icon uses a fresh staffed observation when available, otherwise
the nearest usable Vedur forecast icon within one hour of now. The entity
attributes show the icon's source, station and time, as well as the observation
and forecast stations' owners and data status. Temperature, wind and
other current measurements do not fall back to the forecast. If no suitable
icon exists, the condition stays **Unknown**. The **Next hourly forecast
condition** sensor remains separate and shows the icon for the first upcoming
forecast point.

**Hourly precipitation** is the measured amount in millimeters for one completed
hour, not a live rate. For Home, people, and trackers, it follows the selected
observation station only if the readings identify that same instrument. An AWS
station missing from the website map can still supply rain by its station ID.
An incomplete hour is retried, but a missing interval is not zero.
Numeric readings at a fixed station support Home Assistant
long-term statistics; moving measurements and individual rain amounts do not.
Use the integration's **Download diagnostics** to see the requested hour and
last result even when the rain sensor is unavailable. Available weather
entities show the same details in `hourly_precipitation_details`. Diagnostics
include public station IDs but omit tracked entity IDs and coordinates.

The **Hourly** forecast shows Vedur's original times, including three- and
six-hour steps farther out. Use each point's `datetime` in automations rather
than assuming one hour between rows. Forecast precipitation is separate from
measured rain and is provided only for verified one-hour amounts. Daily and
twice-daily summaries are not supplied.

Use `vedur_is.get_forecast_for_location` with `latitude` and `longitude` to get
the same forecast times, the nearest forecast site's name, and its distance
without adding an entity.

Requires Home Assistant 2026.10 or later. This rewrite is a **fresh install**,
not a normal HACS upgrade: back up Home Assistant and remove the old Vedur entry
before installing and configuring this version. Old entries are not migrated,
and dashboard or automation references may need updating.

This is an independent, unofficial project. It is not created, maintained,
approved, or endorsed by the Icelandic Meteorological Office (IMO), and is not
affiliated with that organisation. Provider names identify data sources only.
The bundled artwork is not the IMO logo. The [code license](LICENSE) does not
cover upstream weather data or trademarks; see the [IMO website terms](https://en.vedur.is/about-imo/the-web/conditions).
Place search uses the [IS 50V place-name dataset](https://www.natt.is/is/frettir/2020/12/jolagjof-gagnagruparans)
from the National Land Survey of Iceland.

[Release validation](research/RELEASE_READINESS.md) · [Milestones](MILESTONES.md)
