# Home, People, and Trackers

Resolve one location, then choose observation and forecast stations independently. These limits are guardrails, not evidence that a distant station describes your street.

| Decision | Rule |
| --- | --- |
| Coordinates | Home zone, or valid person/tracker latitude and longitude. Don't reuse attributes from an unavailable source. |
| Person fallback | If both coordinates are absent, use `zone.home` or a unique matching named zone. No guessing partial coordinates or zone lookup for trackers. |
| Observations | Usable candidate within **10 km**; prefer a nearby station with a usable temperature, then take all fields from that station. |
| Forecast | Separately select a usable chart within **25 km**. |
| Automatic fallback | At most **2 km farther** than nearest, still within the product's cap. Expose both stations and why. |
| Explicit override | Honour within the same cap. If unusable, report unavailable rather than substitute. |

## 8B1: Shared Station Runtime

Cache and deduplicate by **product + station ID**, not person or coordinates. A location change invalidates the previous binding. A late reply for an abandoned binding can't reappear.

## 8B2: Location Entities

- Home, person and tracker weather show measurements, forecast, and both chosen stations with distance and timing.
- Rain follows the chosen measurement station when a verified hourly amount exists. Measured condition needs a fresh staffed report; the weather display can use a labeled forecast icon.
- Manually selected fixed sites don't follow a person. An unambiguous same-name record within 100 m can supply a co-located product, not fill missing measurement fields.

## 8C: Bounded Acceptance Review

Tests cover movement within and across station areas, a move away and back during a request, stale fallback, missing fields, invalid GPS, reloads, and request sharing. No Tesla-specific fields are parsed.

[HA presentation](HA_PRESENTATION.md) · [Selection code](../custom_components/vedur_is/location.py) · [Station evidence](STATION_ADMISSION.md).
