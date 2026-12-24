# Icelandic Met Office Weather for Home Assistant

Icelandic weather observations, forecasts, and warnings for Home Assistant. Follow Home, a person or device tracker, or a weather station you pick on a map.

**Requires Home Assistant 2026.10 or newer.**

This community fork (v0.2.3) adds derived daily forecasts to the original [hakong/vedur-is-home-assistant](https://github.com/hakong/vedur-is-home-assistant) integration. Existing configuration and entity IDs are unchanged. See [daily forecast semantics](docs/usage.md#forecast-daily-summary).

## Install

1. In HACS, [add this repository as a custom integration](https://www.hacs.xyz/docs/faq/custom_repositories/): `https://github.com/Klaufi/vedur-is-home-assistant`.
2. Download **Icelandic Met Office Weather** from this fork (select `main` if no release is available) and restart Home Assistant. If the upstream integration is already installed, retain its config entries; replace its integration code as described under manual installation.
3. Go to **Settings → Devices & services → Add integration** and choose **Icelandic Met Office Weather**.

[Manual installation](docs/usage.md#manual-installation) · [Fork source](https://github.com/Klaufi/vedur-is-home-assistant/tree/main)

## Choose what to follow

| For | Choose |
| --- | --- |
| Home and people | **Home and people** |
| One person or a device tracker | **Home, person or device tracker** |
| Specific stations | **Weather stations** or **Search or pick on map** |
| Weather warnings | **Iceland weather alerts**, optionally filtered to people or HA zones |

Add more places from **Vedur.is Weather → Add location**. For phone notifications, use the [local weather alerts blueprint](blueprints/automation/vedur_is/notify_local_alerts.yaml).

## What the readings mean

- **Measurements** come from observing stations. Missing measurements stay missing; a forecast never fills them in.
- **The current weather icon** is from the forecast closest to now, not an observation of the sky.
- **Forecasts** keep the provider's original timestamps, including wider intervals later on. Home Assistant's hourly forecast action preserves these points. The daily action derives summaries from sufficiently covered upcoming Icelandic days; twice-daily summaries are not supported.
- **Measured precipitation** is an amount in mm for a completed clock hour, not current rain intensity.

[Setup and troubleshooting](docs/usage.md) · [Upgrading from 0.1.x](docs/usage.md#upgrading-from-01x) · [Report an issue](https://github.com/hakong/vedur-is-home-assistant/issues) · [Contributing](CONTRIBUTING.md)

## Attribution

Independent and unofficial; not created, maintained, approved, or endorsed by the Icelandic Meteorological Office (IMO). Weather data: [IMO](https://www.vedur.is/) ([website terms](https://en.vedur.is/about-imo/the-web/conditions)). The artwork is not the IMO logo. The [code license](LICENSE) does not cover upstream data or trademarks.
