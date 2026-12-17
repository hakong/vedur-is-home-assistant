"""Download source status without Home coordinates or entity IDs."""

from .location_group import LocationGroup
from .location_runtime import LocationRuntime
from .rain import RAIN
from .rain_coordinator import RainCoordinator

_SOURCE_KEYS = (
    "selection_reason",
    "station_id",
    "station_name",
    "station_owner",
    "candidate_statuses",
    "candidate_last_results",
)


def _location_diagnostics(location):
    sources = {}
    for product in location.products:
        attrs = location.attributes(product)
        sources[attrs["source_product"]] = {key: attrs[key] for key in _SOURCE_KEYS}
    result = {
        "kind": "station" if location.fixed else "tracked_location",
        "sources": sources,
    }
    if RAIN in location.products:
        result["hourly_precipitation"] = location.rain_attributes()
    return result


async def async_get_config_entry_diagnostics(hass, entry):
    runtime = getattr(entry, "runtime_data", None)
    if isinstance(runtime, LocationGroup):
        return {
            "locations": [_location_diagnostics(r) for r in runtime.locations.values()]
        }
    if isinstance(runtime, LocationRuntime):
        return {"locations": [_location_diagnostics(runtime)]}
    if isinstance(runtime, RainCoordinator):
        return {"hourly_precipitation": runtime.attributes}
    return {"entry_state": entry.state.value}
