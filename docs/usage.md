# Using Icelandic Met Office Weather

## Manual installation

1. Download the source archive for the [latest stable release](https://github.com/hakong/vedur-is-home-assistant/releases/latest).
2. Copy the archive's `custom_components/vedur_is` directory to `/config/custom_components/vedur_is` on Home Assistant. Check that `manifest.json` is directly inside it.
3. Restart Home Assistant and add **Icelandic Met Office Weather** from **Settings → Devices & services → Add integration**.

## Upgrading from 0.1.x

Back up Home Assistant before updating. Install the update and restart normally; don't remove your integration entries. Existing enabled locations and compatible entities keep their IDs.

- **Rain:** The old intensity sensors in mm/h are retired. Use the new **Hourly precipitation** entity for a completed-hour amount in mm. Update references to the retired sensors.
- **Forecasts:** Hourly forecasts are on by default. [Enable the other views](#forecast-daily-summary) if your automations request `daily` or `twice_daily`.
- **Statistics:** Version 0.2.1 restores long-term statistics for numeric Home, person, and tracker measurements. No need to delete older statistics. Moving-location statistics describe the weather along that location's path.
- **Downgrade:** To go back to 0.1.12 after migration, restore a Home Assistant backup made before the upgrade, not just the older code.

## Locations and stations

- **Add location** on the weather service adds more places without reinstalling the integration. Fixed stations show their provider and listed capabilities under **Service info**; each can have an optional HA area.
- Home, a person, or a tracker can use different nearby stations for observations and forecasts. The entity identifies both. Use **Reconfigure** to change Home's station choices or retarget a person or tracker without changing its weather entity ID.
- A manual choice stays pinned even if readings stop. Select **Nearby station (automatic)** to let the integration pick another eligible station.
- A combined picker label such as **Reykjavík (1 / 1470)** identifies two provider lookups for the same site: website forecast route 1 and automatic instrument 1470 for observations.

## Forecasts, rain, and units

- To query a place without adding an entity, call `vedur_is.get_forecast_for_location` with `latitude` and `longitude`. The action fails with an error if no usable forecast is available.
- Each hourly forecast keeps its provider timestamp. Later points may be three or six hours apart; hourly rain is included only where a one-hour amount is known.
- **Hourly precipitation** uses official measured rain. It requires a numeric total covering all six reports for the completed clock hour. An incomplete or missing result is not zero.
- Standalone wind sensors default to m/s. To show m/s in weather cards and forecasts, change the wind unit in each weather entity's settings.

### Forecast daily summary

Under **Settings → Devices & services → Icelandic Met Office Weather**, select **Configure** on the weather service. Turn on **Enable daily and twice-daily forecasts** for all its locations. This is off by default.

| `weather.get_forecasts` type | What you get (Icelandic time, UTC) |
| --- | --- |
| `daily` | Veður's high and low, noon wind and noon icon. Today's forecast may cover only the remaining hours. |
| `twice_daily` | Forecasts at 12:00 and 00:00 on their actual dates. These are snapshots, not 12-hour highs, lows or rain totals. |

Daily rain is Veður's total, checked against intervals covering midnight to midnight. If coverage is uncertain or the amounts disagree, rain is omitted, not set to zero.

Both views share one additional feed per forecast station. Data expires after an hour without a valid response. Hourly forecasts and the one-off location action are unchanged.

## Local weather alerts

Select people or zones under **Iceland weather alerts → People and places**. Each gets a local alert sensor in addition to nationwide alerts. Import the [local alerts blueprint](../blueprints/automation/vedur_is/notify_local_alerts.yaml) using its GitHub URL, then choose the local sensor and a Companion App device.

- Locations are checked inside Home Assistant. Coordinates are not sent to the Met Office.
- Person alerts require a position no more than 30 minutes old. On the same tracker, only changed coordinates or GPS accuracy refresh that time. Reloading the integration preserves the check in memory. After a full HA restart, the first position uses the tracker's update time, which may include non-GPS changes.
- **Unknown** means HA cannot confirm the location or warning coverage, for example when a warning lists no areas. **Unavailable** means the alert feed is not current. Neither means there are no warnings.
- The blueprint notifies on a new matching warning, entry into a warning area, or an increase in severity. An upcoming warning starting does not notify twice. Restarting HA or regaining a location can remind you about a warning still in effect.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| No temperature at a fixed station | The station picker shows listed capabilities, not a guarantee for every field. Fixed stations don't borrow readings from neighbours. |
| Home, person, or tracker shows no measurements | Check the source location and station choice. An old measurement expires after 30 minutes by default, or at most 70 minutes for a verified slower station. |
| No weather icon | The icon needs a usable forecast within an hour of now. **Next hourly forecast condition** describes a separate, upcoming point. |
| Readings stop updating | Check the Home Assistant log. Each affected feed logs a warning when updates start failing, and an info message when they resume. Requests skipped during a shared rate-limit cooldown are only logged at debug level. |
| No precipitation reading | Inspect `hourly_precipitation_details` on the weather entity. An incomplete hour does not become a zero. |

When [reporting an issue](https://github.com/hakong/vedur-is-home-assistant/issues), include the HA and integration versions, the station if known, and **Download diagnostics** from the affected entry. Diagnostics omit tracker IDs and coordinates; review any attachments before posting.
