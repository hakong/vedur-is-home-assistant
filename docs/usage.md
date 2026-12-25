# Using Icelandic Met Office Weather

## Manual installation

1. Download the source archive for the [latest stable release](https://github.com/hakong/vedur-is-home-assistant/releases/latest).
2. Copy the archive's `custom_components/vedur_is` directory to `/config/custom_components/vedur_is` on Home Assistant. Check that `manifest.json` is directly inside it.
3. Restart Home Assistant and add **Icelandic Met Office Weather** from **Settings → Devices & services → Add integration**.

## Upgrading from 0.1.x

Back up Home Assistant before updating. Install the update and restart normally; don't remove your integration entries. Existing enabled locations and compatible entities keep their IDs.

- **Rain:** The old intensity sensors in mm/h are retired. Use the new **Hourly precipitation** entity for a completed-hour amount in mm. Update references to the retired sensors.
- **Forecasts:** In automations, request `type: hourly` for original weather points and use each point's `datetime`. For daily or twice-daily summaries, see the setting below.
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

### Daily and twice-daily forecasts

On the **Vedur.is Weather** service, choose **Configure** and turn on **Enable daily and twice-daily forecasts**. The setting is off by default and applies to all its weather locations. The weather dialog labels both as derived. In automations, use `weather.get_forecasts` with `type: daily` or `type: twice_daily`. Both use the hourly forecast cache and make no additional API calls.

| | Daily | Twice daily |
| --- | --- | --- |
| Period (Icelandic time) | Midnight to midnight | Day 08:00–18:00, night 18:00–08:00 |
| Icon | Most common condition by duration from 08:00 to 18:00 | Most common condition by duration in the period |

- Only upcoming periods covered by the forecast sequence are shown. A gap in the hourly data is not treated as a model's three- or six-hour step.
- High and low are the extrema of the available samples within the period, not official daily extremes. Wind is the strongest sampled wind speed and its direction, not a gust. Missing samples can prevent a summary value.
- If less than two-thirds of the icon window has known conditions, the icon is omitted. Night icons aren't converted to sunny.
- Rain is a total in mm across the whole period. It is absent if any preceding-hour amount is unknown or cannot be verified. An hour ending at the period boundary belongs to the period that just ended.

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
