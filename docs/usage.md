# Using Icelandic Met Office Weather

## Manual installation

1. Download the [fork main branch source archive](https://github.com/Klaufi/vedur-is-home-assistant/archive/refs/heads/main.zip). Back up Home Assistant before replacing an existing installation.
2. Copy the archive's `custom_components/vedur_is` directory to `/config/custom_components/vedur_is` on Home Assistant. Check that `manifest.json` is directly inside it.
3. Restart Home Assistant. If already installed, keep the existing entries; otherwise add **Icelandic Met Office Weather** from **Settings → Devices & services → Add integration**. Only one repository can supply the `vedur_is` domain at a time.

## Upgrading from 0.1.x

Back up Home Assistant before updating. Install the update and restart normally; don't remove your integration entries. Existing enabled locations and compatible entities keep their IDs.

- **Rain:** The old intensity sensors in mm/h are retired. Use the new **Hourly precipitation** entity for a completed-hour amount in mm. Update references to the retired sensors.
- **Forecasts:** In automations, request `type: hourly` and use each point's `datetime`. In this fork, v0.2.3 restores derived daily summaries; twice-daily summaries remain unsupported.
- **Statistics:** Version 0.2.1 restores long-term statistics for numeric Home, person, and tracker measurements. No need to delete older statistics. Moving-location statistics describe the weather along that location's path.
- **Downgrade:** To go back to 0.1.12 after migration, restore a Home Assistant backup made before the upgrade, not just the older code.

## Locations and stations

- **Add location** on the weather service adds more places without reinstalling the integration. Fixed stations show their provider and listed capabilities under **Service info**; each can have an optional HA area.
- Home, a person, or a tracker can use different nearby stations for observations and forecasts. The entity identifies both. Use **Reconfigure** to change Home's station choices or retarget a person or tracker without changing its weather entity ID.
- A manual choice stays pinned even if readings stop. Select **Nearby station (automatic)** to let the integration pick another eligible station.
- A combined picker label such as **Reykjavík (1 / 1470)** identifies two provider lookups for the same site: website forecast route 1 and automatic instrument 1470 for observations.

## Forecasts, rain, and units

- To query a place without adding an entity, call `vedur_is.get_forecast_for_location` with `latitude` and `longitude`.
- Each forecast keeps its provider timestamp. Later points may be three or six hours apart; forecast rain is included only where a one-hour amount is known.
- **Hourly precipitation** uses official measured rain. It requires a numeric total covering all six reports for the completed clock hour. An incomplete or missing result is not zero.
- Standalone wind sensors default to m/s. To show m/s in weather cards and forecasts, change the wind unit in each weather entity's settings.

### Forecast daily summary

The same weather entities now support `weather.get_forecasts` with `type: daily`. No new network requests are needed, and the original mixed-step hourly forecasts are unchanged.

- Future calendar days use Icelandic time (UTC). Today is excluded because the cached hourly view removes elapsed points.
- A day needs at least four forecast points, its first point within the first six hours, its last within six hours of midnight, and no internal gap greater than six hours. Incomplete days are omitted.
- High/low are the extrema of valid sampled temperatures, not official continuous-day extremes. If any sample is missing temperature, both extrema are omitted.
- The representative icon is the time-weighted dominant known condition, with adverse conditions preferred for ties. Clear-night becomes sunny for a daily icon. This summary does not replace weather warnings.
- Wind speed is a time-weighted mean of available forecast intervals when all wind samples are present.
- Precipitation is reported only if verified preceding-hour amounts cover the complete 00:00–24:00 interval. The next midnight's rain belongs to the preceding day. Unverified three-/six-hour precipitation, missing values and incomplete coverage are omitted, never represented as zero.
- Original availability, expiry, station selection, IDs and observation logic are unchanged.

## Local weather alerts

Select people or zones under **Iceland weather alerts → People and places**. Each gets a local alert sensor in addition to nationwide alerts. Import the [local alerts blueprint](../blueprints/automation/vedur_is/notify_local_alerts.yaml) using its GitHub URL, then choose the local sensor and a Companion App device.

- The integration compares locations to warning boundaries inside Home Assistant. Coordinates are not sent to the Met Office. A person needs a recent GPS fix; unchanged coordinates and accuracy are not taken as evidence of a new fix.
- **Unknown** means HA cannot confirm the location or warning coverage. **Unavailable** means the alert feed is not current. Neither means there are no warnings.
- The blueprint notifies on a new matching warning, entry into a warning area, or an increase in severity. An upcoming warning starting does not notify twice. Restarting HA or regaining a location can remind you about a warning still in effect.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| No temperature at a fixed station | The station picker shows listed capabilities, not a guarantee for every field. Fixed stations don't borrow readings from neighbours. |
| Home, person, or tracker shows no measurements | Check the source location and station choice. An old measurement expires after 30 minutes by default, or at most 70 minutes for a verified slower station. |
| No weather icon | The icon needs a usable forecast within an hour of now. **Next hourly forecast condition** describes a separate, upcoming point. |
| No precipitation reading | Inspect `hourly_precipitation_details` on the weather entity. An incomplete hour does not become a zero. |

When [reporting an issue](https://github.com/hakong/vedur-is-home-assistant/issues), include the HA and integration versions, the station if known, and **Download diagnostics** from the affected entry. Diagnostics omit tracker IDs and coordinates; review any attachments before posting.
