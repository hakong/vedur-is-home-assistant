# Using Icelandic Met Office Weather

## Manual installation

1. Download the source archive for the [latest stable release](https://github.com/hakong/vedur-is-home-assistant/releases/latest).
2. Copy the archive's `custom_components/vedur_is` directory to `/config/custom_components/vedur_is` on Home Assistant. Check that `manifest.json` is directly inside it.
3. Restart Home Assistant and add **Icelandic Met Office Weather** from **Settings → Devices & services → Add integration**.

## Upgrading from 0.1.x

Back up Home Assistant before updating. Install the update and restart normally; don't remove your integration entries. Existing enabled locations and compatible entities keep their IDs.

- **Rain:** The old intensity sensors in mm/h are retired. Use the new **Hourly precipitation** entity for a completed-hour amount in mm. Update references to the retired sensors.
- **Forecasts:** In automations, request `type: hourly` and use each point's `datetime`. Daily forecasts are optional and disabled by default; twice-daily summaries remain unsupported.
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

Under **Settings → Devices & services → Veður.is Weather → Configure**, turn on **Enable daily forecasts** to use `weather.get_forecasts` with `type: daily` (or a daily dashboard forecast). The option applies to all forecast-capable locations in that weather entry, including locations added later, and defaults to off.

- The station-summary endpoint supplies the high and low temperatures, noon wind speed and direction, and noon weather icon. Missing or invalid values are omitted; there is no averaging or substitution of a night icon.
- Calendar days follow Icelandic time (UTC). The current day can have a partial forecast; the provider's temperatures and noon readings are returned where available.
- Rain uses the provider's daily amount only when its grouped forecast intervals corroborate complete 00:00–24:00 coverage. The next midnight belongs to the preceding day's total. Missing/ambiguous intervals or a mismatched total omit rain, not zero.
- The separate station-summary feed is requested only when enabled, shared by consumers of the same forecast station, and expires after an hour without a valid response. The hourly chart, one-off location action, IDs, station selection and observation logic are unchanged. Disabling daily forecasts stops the additional feed when its last consumer leaves.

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
