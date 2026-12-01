"""Set up station measurements, hourly forecasts, locations and weather alerts."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
)

from . import station_runtime
from .api import ApiError, OfficialApi
from .const import DOMAIN
from .directory import encode_fixed_products, fixed_products, fixed_sites
from .location import LIMIT_KM, distance_km
from .location_runtime import OVERRIDES, source_location, valid_source
from .stations import (
    FIXED_FORECAST_STATIONS,
    FORECAST_STATIONS,
    PILOT_STATIONS,
    RAIN_STATIONS,
    SYNOP_STATIONS,
)


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up weather for a place or a separate alert feed."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(
            step_id="user",
            menu_options=["place_location", "place_station", "alerts"],
        )

    async def async_step_feeds(self, user_input=None):
        """Keep the earlier comparison harness working outside the Add integration menu."""
        return self.async_show_menu(
            step_id="feeds",
            menu_options=[
                "temperature",
                "rain",
                "forecast",
                "location",
                "present_weather",
            ],
        )

    async def async_step_place_station(self, user_input=None):
        rows, _ = await station_runtime(self.hass).directory.discover(fixed=True)
        stations = dict(fixed_sites(rows))
        errors = {}
        if user_input is not None:
            selected = user_input.get("station_id")
            if selected not in {str(sid) for sid in stations}:
                errors["station_id"] = "unsupported_station"
            else:
                sid = int(selected)
                await self.async_set_unique_id(f"place_station_{sid}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=stations[sid],
                    data={
                        "place": 1,
                        "station_id": sid,
                        "products": encode_fixed_products(fixed_products(rows, sid)),
                    },
                )
        if not stations:
            errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="place_station",
            data_schema=vol.Schema(
                {
                    vol.Required("station_id"): SelectSelector(
                        SelectSelectorConfig(options=self._station_options(stations))
                    )
                }
            ),
            errors=errors,
        )

    async def _place_stations(self):
        rows, _ = await station_runtime(self.hass).directory.discover()
        return rows

    def _place_station_choices(self, rows, source):
        location = source_location(self.hass, source)
        choices, out_of_range = {}, {}
        for product, key in OVERRIDES.items():
            ranked = sorted(
                (
                    (distance_km(location, c.location) if location else 0),
                    c.name.casefold(),
                    c.station_id,
                    c,
                )
                for c in rows[product]
            )
            choices[key] = {
                sid: f"{site.name} ({sid})"
                + (f" - {distance:.1f} km" if location else "")
                for distance, _, sid, site in ranked
            }
            out_of_range[key] = {
                sid for distance, _, sid, _ in ranked if distance > LIMIT_KM[product]
            }
        return choices, out_of_range

    @staticmethod
    def _check_override_distances(overrides, out_of_range, previous=None):
        previous = previous or {}
        return {
            key: "station_out_of_range"
            for key, sid in overrides.items()
            if sid in out_of_range[key] and sid != previous.get(key)
        }

    async def async_step_place_location(self, user_input=None):
        source = (user_input or {}).get("source_entity_id", "zone.home")
        rows = await self._place_stations()
        choices, out_of_range = self._place_station_choices(
            rows, source if valid_source(source) else "zone.home"
        )
        errors = {}
        overrides = None
        if user_input is not None:
            overrides = self._overrides(user_input, choices)
            if not valid_source(source):
                errors["source_entity_id"] = "invalid_location_source"
            elif overrides is None:
                errors["base"] = "unsupported_station"
            elif not (
                errors := self._check_override_distances(overrides, out_of_range)
            ):
                await self.async_set_unique_id(f"location_pilot_{source}")
                self._abort_if_unique_id_configured()
                state = self.hass.states.get(source)
                return self.async_create_entry(
                    title="Home"
                    if source == "zone.home"
                    else (state.name if state else source.split(".", 1)[1]),
                    data={
                        "place": 1,
                        "source_entity_id": source,
                        "source_identity": self.flow_id,
                        **overrides,
                    },
                )
        return self.async_show_form(
            step_id="place_location",
            data_schema=vol.Schema(
                {
                    **self._location_schema(
                        source if valid_source(source) else "zone.home"
                    ),
                    **self._override_schema(overrides, choices),
                }
            ),
            errors=errors,
        )

    def _location_schema(self, default="zone.home", *, allow_home=True):
        return {
            vol.Required("source_entity_id", default=default): EntitySelector(
                EntitySelectorConfig(
                    include_entities=[
                        *(["zone.home"] if allow_home else []),
                        *(
                            s.entity_id
                            for s in self.hass.states.async_all()
                            if valid_source(s.entity_id) and s.entity_id != "zone.home"
                        ),
                    ]
                )
            ),
        }

    @staticmethod
    def _station_options(stations):
        return [
            {"value": str(sid), "label": f"{name} ({sid})"}
            for sid, name in sorted(
                stations.items(), key=lambda item: (item[1].casefold(), item[0])
            )
        ]

    async def async_step_rain(self, user_input=None):
        errors = {}
        if user_input is not None:
            station_id = user_input.get("station_id")
            if not isinstance(station_id, str) or station_id not in {
                str(sid) for sid in RAIN_STATIONS
            }:
                errors["station_id"] = "unsupported_station"
            else:
                sid = int(station_id)
                await self.async_set_unique_id(f"rain_{sid}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Measured precipitation: {RAIN_STATIONS[sid]}",
                    data={"rain": 1, "station_id": sid},
                )
        return self.async_show_form(
            step_id="rain",
            data_schema=self._station_schema(stations=RAIN_STATIONS),
            errors=errors,
        )

    async def async_step_present_weather(self, user_input=None):
        errors = {}
        if user_input is not None:
            selected = user_input.get("station_id")
            if not isinstance(selected, str) or selected not in {
                str(sid) for sid in SYNOP_STATIONS
            }:
                errors["station_id"] = "unsupported_station"
            else:
                sid = int(selected)
                await self.async_set_unique_id(f"synop_{sid}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Observed weather: {SYNOP_STATIONS[sid]}",
                    data={"synop": 1, "station_id": sid},
                )
        return self.async_show_form(
            step_id="present_weather",
            data_schema=self._station_schema("1", SYNOP_STATIONS),
            errors=errors,
        )

    async def async_step_location(self, user_input=None):
        errors = {}
        if user_input is not None:
            source = user_input.get("source_entity_id")
            if not valid_source(source):
                errors["base"] = "invalid_location_source"
            else:
                overrides = self._overrides(user_input)
                if overrides is None:
                    errors["base"] = "unsupported_station"
                else:
                    await self.async_set_unique_id(f"location_pilot_{source}")
                    self._abort_if_unique_id_configured()
                    state = self.hass.states.get(source)
                    return self.async_create_entry(
                        title="Home"
                        if source == "zone.home"
                        else state.name
                        if state
                        else source.split(".", 1)[1],
                        data={
                            "location_pilot": 1,
                            "source_entity_id": source,
                            **overrides,
                        },
                    )
        fields = {
            **self._location_schema(),
            **self._override_schema(),
        }
        return self.async_show_form(
            step_id="location", data_schema=vol.Schema(fields), errors=errors
        )

    @staticmethod
    def _overrides(user_input, choices=None):
        result = {}
        for key, stations in (
            choices
            if choices is not None
            else {
                "observation_override": PILOT_STATIONS,
                "forecast_override": FORECAST_STATIONS,
            }
        ).items():
            value = user_input.get(key, "auto")
            if value != "auto" and value not in {str(s) for s in stations}:
                return None
            result[key] = None if value == "auto" else int(value)
        return result

    @staticmethod
    def _override_schema(data=None, choices=None):
        data = data or {}
        return {
            vol.Required(
                key, default=str(data[key]) if data.get(key) is not None else "auto"
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[
                        {
                            "value": "auto",
                            "label": "Nearby station (automatic)",
                        },
                        *(
                            {
                                "value": str(s),
                                "label": name,
                            }
                            for s, name in stations.items()
                        ),
                    ]
                )
            )
            for key, stations in (
                choices
                if choices is not None
                else {
                    "observation_override": PILOT_STATIONS,
                    "forecast_override": FORECAST_STATIONS,
                }
            ).items()
        }

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        place = entry.data.get("place") == 1 and "source_entity_id" in entry.data
        if not place and entry.data.get("location_pilot") != 1:
            return self.async_abort(reason="reconfigure_not_supported")
        original = entry.data["source_entity_id"]
        retargetable = place and original != "zone.home"
        source = (
            (user_input or {}).get("source_entity_id", original)
            if retargetable
            else original
        )
        source_valid = valid_source(source) and (
            source != "zone.home" or original == "zone.home"
        )
        choices, out_of_range = None, {}
        if place:
            choices, out_of_range = self._place_station_choices(
                await self._place_stations(), source if source_valid else original
            )
            for key, stations in choices.items():
                if entry.data[key] is not None:
                    stations.setdefault(
                        entry.data[key],
                        f"Previously selected station ({entry.data[key]})",
                    )
        errors = {}
        overrides = None
        if user_input is not None:
            overrides = self._overrides(user_input, choices)
            if not source_valid:
                errors["source_entity_id"] = "invalid_location_source"
            elif overrides is None:
                errors["base"] = "unsupported_station"
            elif not place or not (
                errors := self._check_override_distances(
                    overrides, out_of_range, entry.data if source == original else None
                )
            ):
                updates = {**overrides}
                if source != original:
                    await self.async_set_unique_id(f"location_pilot_{source}")
                    self._abort_if_unique_id_configured()
                    updates.update(
                        source_entity_id=source,
                        source_identity=entry.data.get("source_identity", original),
                    )
                unique_id = (
                    f"location_pilot_{source}"
                    if source != original
                    else entry.unique_id
                )
                if entry.state is ConfigEntryState.LOADED:
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, **updates}, unique_id=unique_id
                    )
                    entry.runtime_data.apply_station_overrides()
                    return self.async_abort(reason="reconfigure_successful")
                return self.async_update_reload_and_abort(
                    entry, data_updates=updates, unique_id=unique_id
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    **(
                        self._location_schema(
                            source if source_valid else original, allow_home=False
                        )
                        if retargetable
                        else {}
                    ),
                    **self._override_schema(overrides or entry.data, choices),
                }
            ),
            errors=errors,
        )

    async def async_step_forecast(self, user_input=None):
        errors = {}
        if user_input is not None:
            selected = user_input.get("station_id")
            if not isinstance(selected, str) or selected not in {
                str(s) for s in FIXED_FORECAST_STATIONS
            }:
                errors["station_id"] = "unsupported_station"
            else:
                await self.async_set_unique_id(f"forecast_pilot_{selected}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Hourly forecast: {FIXED_FORECAST_STATIONS[int(selected)]}",
                    data={"forecast_pilot": 1, "station_id": int(selected)},
                )
        return self.async_show_form(
            step_id="forecast",
            data_schema=self._station_schema(stations=FIXED_FORECAST_STATIONS),
            errors=errors,
        )

    async def async_step_alerts(self, user_input=None):
        await self.async_set_unique_id("cap_pilot_iceland")
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(
                title="Iceland weather alerts",
                data={"cap_pilot": 1, "language": user_input["language"]},
            )
        return self.async_show_form(
            step_id="alerts",
            data_schema=vol.Schema(
                {vol.Required("language", default="en"): vol.In(["en", "is"])}
            ),
        )

    async def async_step_temperature(self, user_input=None):
        errors = {}
        if user_input is not None:
            selected = user_input.get("station_id", "1474")
            if not isinstance(selected, str) or selected not in {
                str(station) for station in PILOT_STATIONS
            }:
                return self.async_show_form(
                    step_id="temperature",
                    data_schema=self._station_schema(),
                    errors={"station_id": "unsupported_station"},
                )
            station_id = int(selected)
            # Keep the original pilot identity; new stations cannot collide with it.
            await self.async_set_unique_id(
                "temperature_pilot_1474"
                if station_id == 1474
                else f"observation_pilot_{station_id}"
            )
            self._abort_if_unique_id_configured()
            cache = (
                self.hass.data.setdefault(DOMAIN, {})
                .setdefault("metadata", {})
                .setdefault(station_id, {})
            )
            now = self.hass.loop.time()
            try:
                if now < cache.get("retry_at", 0):
                    raise ApiError("metadata_backoff")
                if now < cache.get("expires_at", 0):
                    station = cache["station"]
                else:
                    station = await OfficialApi(
                        async_get_clientsession(self.hass)
                    ).station(station_id)
                    cache.update(
                        station=station, expires_at=self.hass.loop.time() + 86400
                    )
            except ApiError as err:
                if err.reason != "metadata_backoff":
                    cache["retry_at"] = self.hass.loop.time() + max(
                        300, err.retry_after
                    )
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title=f"Observations: {station['name']}",
                    data={"research_pilot": 1, "station": station},
                )
        return self.async_show_form(
            step_id="temperature",
            data_schema=self._station_schema(
                user_input.get("station_id", "1474") if user_input else "1474"
            ),
            errors=errors,
        )

    @staticmethod
    def _station_schema(default="1474", stations=PILOT_STATIONS):
        return vol.Schema(
            {
                vol.Required("station_id", default=default): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            {"value": str(station), "label": label}
                            for station, label in stations.items()
                        ]
                    )
                ),
            }
        )
