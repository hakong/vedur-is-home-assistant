# Icelandic Met Office Weather for Home Assistant

Measured weather and forecasts for Iceland, with the station and time behind each value.

**Requirements:** Home Assistant 2026.10+. The rewrite is a **fresh install**, not a normal HACS upgrade. Back up HA and remove the old Vedur entry before switching to the same domain. Old entries do not migrate; dashboard and automation IDs may need updating. The separate production comparison is not a public release.

## Set up

| Want to see | Choose |
| --- | --- |
| Home and existing people | **Home and people** |
| One person or device tracker | Add that location; use **Reconfigure** to retarget without changing its weather entity ID |
| Fixed stations | Select several at once, or **Search or pick on map** for nearby choices |
| Alerts | Add the separate, optional **Iceland weather alerts** service |

One **Vedur.is Weather** service contains the selected locations. Use **Add location** to expand it. Fixed station owners appear under **Service info**. Area assignment is optional; station names don't create HA areas.

The picker shows advertised products and a snapshot of recent fields (UTC), not a promise that every field will always report. The station page lists its products under **Service info**.

For a person or tracker, select **Choose stations manually** to see distances from that location. A manual choice stays pinned when you move. For Home, **Reconfigure** opens the station choices directly.

## Read the weather

| Item | What it means |
| --- | --- |
| Temperature, wind, humidity and pressure | Official measurements from one station, never filled from a forecast. A fixed site does not borrow measurements from a neighboring site. |
| Current icon | The selected forecast's usable icon closest to now, within one hour. Source and time are visible. No suitable icon means **Unknown**. **Next hourly forecast condition** is separate and shows the first upcoming point. |
| Hourly precipitation | Measured **mm for a completed clock hour** from the official API. Requires a numeric total and six measurements. Missing is not zero. |
| Forecast | **Hourly** shows original Vedur timestamps, including 3- and 6-hour steps. Use `datetime` in automations. Only verified one-hour forecast rain amounts are returned; no daily or twice-daily summaries. |
| History | Fixed numeric measurements support long-term statistics. Moving measurements and individual rain amounts do not. |

Home, people and trackers can use different nearby stations for measurements and forecasts. The weather entity identifies both. Observations expire after 30 minutes by default, up to 70 minutes for verified slower stations. HA can reuse a reporting schedule confirmed within 24 hours after restart, but not an old reading.

Multiple IDs in one station choice mean the site uses different lookups. For example, **Reykjavík (1 / 1470)** uses automatic measurements, including rain, from 1470 on `api.vedur.is` and the website's route 1 for its forecast. A forecast-only site has no measured rain.

- **Wind units:** Individual wind sensors default to m/s. For weather cards and forecasts, open the weather entity's settings and select **m/s** as the wind speed unit. This is per entity.
- **One-off forecast:** call `vedur_is.get_forecast_for_location` with `latitude` and `longitude`. No entity is created.
- **Debug missing data:** use **Download diagnostics** or the weather entity's `hourly_precipitation_details`. Diagnostics omit tracker IDs and coordinates.

## Alerts that follow you

1. In **Iceland weather alerts**, use **People and places** during setup or reconfiguration. Select any combination of people and HA zones, including Home. Each gets a local alert sensor; nationwide alerts stay enabled.
2. For phone notifications, import the [local alerts blueprint](blueprints/automation/vedur_is/notify_local_alerts.yaml) using its published GitHub URL. Choose the local sensor for the person or place you want to monitor, and a Companion App device.

- HA checks your recent GPS fix against the Met Office warning boundaries. No coordinates are sent to the Met Office. HA does not always supply a GPS timestamp. After the initial tracker update, only a change in coordinates or GPS accuracy renews the 30-minute window. If it expires or a boundary is missing, the count is **Unknown**, not zero. **Unavailable** means the feed itself is not current.
- The blueprint notifies on entry into a warning area, a new matching warning, or a matching warning that increases in severity. An upcoming warning starting does not send a second notification. Restarting HA or regaining a GPS fix can remind you about a warning that is still in effect.

## Attribution

Independent and unofficial. Not created, maintained, approved or endorsed by the Icelandic Meteorological Office (IMO). The artwork is not the IMO logo. Data: [IMO](https://www.vedur.is/) ([website terms](https://en.vedur.is/about-imo/the-web/conditions)). The [code license](LICENSE) does not cover upstream data or trademarks.

[Milestones](MILESTONES.md) · [Release validation](research/RELEASE_READINESS.md) · [API quirks](research/API_QUIRKS.md)
