# Using Icelandic Met Office Weather

[Install with HACS](../README.md#install) · [Manual installation](#manual-installation) · [Troubleshooting](#troubleshooting)

## Locations and stations

Under **Settings → Devices & services → Icelandic Met Office Weather**:

| Choose | What happens |
| --- | --- |
| **Add location** | Add Home, people, trackers or fixed stations. |
| **Nearby station (automatic)** | HA picks observation and forecast stations separately. Both names appear on the weather entity. |
| **Reconfigure** | Change a location or pin a station. A pinned station won't switch if readings stop. |

- **Reykjavík (1 / 1470)** means forecast site 1 and observation station 1470.
- **Service info** shows the station owner and listed capabilities. Some readings may be missing.
- Person and tracker history follows the person or device, not a single station.

## Forecast daily summary

**Configure → Enable daily and twice-daily forecasts** applies to all locations in that service. Off by default.

| `weather.get_forecasts` type | What you get (Iceland time, UTC) |
| --- | --- |
| `hourly` | Original timestamps. Later points may be 3 or 6 hours apart. |
| `daily` | High, low, noon wind and noon icon. Today may cover only the remaining hours. |
| `twice_daily` | Snapshots at noon and midnight on their actual dates, not 12-hour totals. |

- Use **timestamps**, not list positions, in automations.
- Hourly rain covers the preceding hour. Daily rain needs a full day matching Veður's total.
- Missing rain is not zero.

### One-off forecast

Get the nearest forecast without adding a station:

```yaml
action: vedur_is.get_forecast_for_location
data:
  latitude: 64.14
  longitude: -21.94
response_variable: outlook
```

**No forecast:** The action now fails instead of returning an empty list.
To continue, set `continue_on_error: true` and check `outlook is defined` before use.

## Local weather alerts

1. Open **Iceland weather alerts → People and places**.
2. Select people or zones. Each gets a local sensor alongside the national counts.
3. For notifications, import the [alert blueprint](../blueprints/automation/vedur_is/notify_local_alerts.yaml) by URL. Pick a local sensor and a Companion App device.

| Local sensor | Meaning |
| --- | --- |
| Number | Matching active and upcoming warnings. Only **0** means none. |
| Unknown | Can't verify the location or warning boundaries. |
| Unavailable | The warning feed is out of date. |

- **Privacy:** HA checks boundaries locally. No GPS coordinates go to Veður.
- **Person alerts:** Coordinates or GPS accuracy must change within 30 minutes.
- **Reload:** Keeps the GPS check. A full HA restart uses the tracker's last update, which may not be GPS.
- **Notifications:** New warning, entry into an area or increased severity. Restarting HA or regaining a location can repeat a warning.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Missing measurements | Check the source station and observation time. Readings expire after 30 minutes, up to 70 for slower stations. |
| Missing rain | Check `hourly_precipitation_details`. **Hourly precipitation** is mm for a completed hour with six measurements, not mm/h. |
| Missing icon | The icon needs a valid forecast within an hour of now. |
| Wind in km/h | Set the weather entity's wind unit to m/s. Standalone wind sensors default to m/s. |
| Updates stopped | Check the HA log for the first failure and recovery. Debug logs include retries. |

**Reporting an issue?** Include HA and integration versions and the affected station.

**Privacy:** Review diagnostics before sharing. Station names and IDs can reveal your approximate location, even without GPS coordinates.

## Manual installation

1. Download and extract the [latest release](https://github.com/hakong/vedur-is-home-assistant/releases/latest).
2. Copy `custom_components/vedur_is` to `/config/custom_components/vedur_is`. Check that `manifest.json` is directly inside.
3. Restart HA. Open **Settings → Devices & services → Add integration → Icelandic Met Office Weather**.
