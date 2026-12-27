"""Set up station measurements, hourly forecasts, locations and weather alerts."""

from types import MappingProxyType

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    LocationSelector,
    LocationSelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from . import station_runtime
from .cap_location import ALERT_LOCATIONS, ALERT_PERSON, alert_targets
from .const import (
    CONF_DAILY_FORECAST,
    CONFIG_VERSION,
    DOMAIN,
    LOCATION_SUBENTRY,
    WEATHER_GROUP_ID,
)
from .directory import (
    capability_label,
    encode_fixed_products,
    fixed_products,
    fixed_sites,
)
from .location import FORECASTS, LIMIT_KM, OBSERVATIONS, coordinates, distance_km
from .location_runtime import OVERRIDES, source_location, valid_source
from .stations import FORECAST_STATIONS, PILOT_STATIONS

PLACE_MENU = (
    "home_people",
    "place_location",
    "place_station",
    "pick_on_map",
)


class WeatherFlow:
    _nearby_position = None

    @staticmethod
    def _reading_hint(hints, sid):
        if hints is None:
            return "Readings not checked"
        return hints.get(sid, "No recent report")

    def _known_location(self, uid):
        return any(
            entry.unique_id == uid
            or any(sub.unique_id == uid for sub in entry.subentries.values())
            for entry in self.hass.config_entries.async_entries(DOMAIN)
        )

    def _configured_sites(self):
        # A combined site's picker ID can change when one catalogue is offline.
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            for item in (entry, *entry.subentries.values()):
                if item.data.get("place") == 1 and "station_id" in item.data:
                    yield item.data

    @staticmethod
    def _same_station(saved, sid, products):
        if saved["station_id"] == sid:
            return True
        for product in (OBSERVATIONS, FORECASTS):
            previous = saved.get("products", {}).get(product)
            if previous and products[product]:
                return previous[0] == products[product][0].station_id
        return False

    async def async_step_place_station(self, user_input=None):
        rows, failed = await station_runtime(self.hass).directory.discover()
        sites = sorted(
            fixed_sites(rows), key=lambda item: (item[1].name.casefold(), item[0])
        )
        point = self._nearby_position
        if point is not None:
            sites = sorted(
                sites, key=lambda item: distance_km(point, item[1].location)
            )[:12]
        stations = dict(sites)
        products = {sid: fixed_products(rows, sid) for sid in stations}
        configured = list(self._configured_sites())
        existing = {
            sid
            for sid in stations
            if any(
                self._same_station(saved, sid, products[sid]) for saved in configured
            )
        }
        errors = {}
        if user_input is not None:
            selected = user_input.get("station_ids", [])
            if not selected or not all(
                sid in {str(k) for k in stations} for sid in selected
            ):
                errors["station_ids"] = "unsupported_station"
            else:
                if all(int(sid) in existing for sid in selected):
                    return self.async_abort(reason="already_configured")
                return await self._finish_places(
                    (
                        f"place_station_{sid}",
                        stations[sid].name,
                        {
                            "place": 1,
                            "station_id": sid,
                            "products": encode_fixed_products(products[sid]),
                        },
                    )
                    for sid in dict.fromkeys(map(int, selected))
                    if sid not in existing
                )
        if not stations:
            errors["base"] = "cannot_connect"
        hints = (
            await station_runtime(self.hass).directory.hints()
            if rows[OBSERVATIONS]
            else None
        )
        options = []
        for sid, site in sites:
            ids = dict.fromkeys(
                (
                    sid,
                    *(
                        item.station_id
                        for candidates in products[sid].values()
                        for item in candidates
                    ),
                )
            )
            label = f"{site.name} ({' / '.join(map(str, ids))})"
            owner = next(
                (
                    item.owner
                    for items in products[sid].values()
                    for item in items
                    if item.owner
                ),
                None,
            )
            if sid in existing:
                label += " (already added)"
            label += " - " + capability_label(products[sid], failed)
            if observed := products[sid][OBSERVATIONS]:
                label += " - " + self._reading_hint(hints, observed[0].station_id)
            if owner:
                label += f" - {owner}"
            if point:
                label = f"{distance_km(point, site.location):.1f} km - {label}"
            options.append({"value": str(sid), "label": label})
        return self.async_show_form(
            step_id="place_station",
            data_schema=vol.Schema(
                {
                    vol.Required("station_ids", default=[]): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=SelectSelectorMode.LIST
                            if point
                            else SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_home_people(self, user_input=None):
        if user_input is not None:
            sources = ["zone.home"] if user_input["home"] else []
            if user_input["people"]:
                sources.extend(sorted(self.hass.states.async_entity_ids("person")))
            defaults = dict.fromkeys(OVERRIDES.values())
            if sources:
                return await self._finish_places(
                    (
                        f"location_pilot_{source}",
                        self._source_name(source),
                        self._source_data(source, defaults),
                    )
                    for source in sources
                )
            return self.async_abort(reason="no_locations_selected")
        return self.async_show_form(
            step_id="home_people",
            data_schema=vol.Schema(
                {
                    vol.Required("home", default=True): BooleanSelector(),
                    vol.Required("people", default=True): BooleanSelector(),
                }
            ),
        )

    def _source_name(self, source):
        if source == "zone.home":
            return "Home"
        state = self.hass.states.get(source)
        return state.name if state else source.split(".", 1)[1]

    def _source_data(self, source, overrides):
        return {
            "place": 1,
            "source_entity_id": source,
            "source_identity": f"{self.flow_id}_{source}",
            **overrides,
        }

    async def async_step_pick_on_map(self, user_input=None):
        errors = {}
        if user_input is not None:
            if point := coordinates(user_input["point"]):
                self._nearby_position = point
                return await self.async_step_place_station()
            errors["point"] = "invalid_map_location"
        point = self._nearby_position
        default = (
            {"latitude": point.latitude, "longitude": point.longitude}
            if point
            else {
                "latitude": self.hass.config.latitude,
                "longitude": self.hass.config.longitude,
            }
        )
        return self.async_show_form(
            step_id="pick_on_map",
            data_schema=vol.Schema(
                {
                    vol.Required("point", default=default): LocationSelector(
                        LocationSelectorConfig(radius=False)
                    )
                }
            ),
            errors=errors,
        )

    async def _place_station_choices(self, source):
        directory = station_runtime(self.hass).directory
        rows, failed = await directory.discover()
        hints = await directory.hints() if rows[OBSERVATIONS] else None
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
                sid: (f"{distance:.1f} km - " if location else "")
                + f"{site.name} ({sid})"
                + (" (out of range)" if distance > LIMIT_KM[product] else "")
                + " - "
                + capability_label(fixed_products(rows, sid), failed)
                + (
                    " - " + self._reading_hint(hints, sid)
                    if product == OBSERVATIONS
                    else ""
                )
                + (f" - {site.owner}" if site.owner else "")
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

    _selected_source = None
    _editing = None

    async def async_step_place_location(self, user_input=None):
        return await self._choose_source(user_input)

    async def _choose_source(self, user_input, entry=None):
        self._editing = entry
        default = entry.data["source_entity_id"] if entry else "zone.home"
        manual = bool(entry and any(entry.data.get(key) for key in OVERRIDES.values()))
        errors = {}
        if user_input is not None:
            source = user_input["source_entity_id"]
            if not valid_source(source) or (entry and source == "zone.home"):
                errors["source_entity_id"] = "invalid_location_source"
            else:
                self._selected_source = source
                if user_input["manual"]:
                    return await self.async_step_choose_stations()
                return await self._save_or_add(
                    source, dict.fromkeys(OVERRIDES.values())
                )
        return self.async_show_form(
            step_id="reconfigure" if entry else "place_location",
            data_schema=vol.Schema(
                {
                    **self._location_schema(default, allow_home=not entry),
                    vol.Required("manual", default=manual): BooleanSelector(),
                }
            ),
            errors=errors,
        )

    async def async_step_choose_stations(self, user_input=None):
        source = self._selected_source
        entry = self._editing
        previous = (
            entry.data if entry and source == entry.data["source_entity_id"] else {}
        )
        choices, out_of_range = await self._place_station_choices(source)
        for key, stations in choices.items():
            if sid := previous.get(key):
                stations.setdefault(sid, f"Previously selected station ({sid})")
        errors = {}
        overrides = None
        if user_input is not None:
            overrides = self._overrides(user_input, choices)
            if overrides is None:
                errors["base"] = "unsupported_station"
            elif not (
                errors := self._check_override_distances(
                    overrides, out_of_range, previous
                )
            ):
                return await self._save_or_add(source, overrides)
        return self.async_show_form(
            step_id="choose_stations",
            data_schema=vol.Schema(
                self._override_schema(overrides or previous, choices)
            ),
            errors=errors,
        )

    async def _save_or_add(self, source, overrides):
        uid = f"location_pilot_{source}"
        if not (entry := self._editing):
            return await self._finish_places(
                [(uid, self._source_name(source), self._source_data(source, overrides))]
            )
        original = entry.data["source_entity_id"]
        if source == original:
            return self._save_location(entry, overrides, entry.unique_id)
        if self._known_location(uid):
            return self.async_abort(reason="already_configured")
        return self._save_location(
            entry,
            {
                **overrides,
                "source_entity_id": source,
                "source_identity": entry.data.get("source_identity", original),
            },
            uid,
            title=self._source_name(source),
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

    async def _reconfigure_location(self, entry, user_input):
        place = entry.data.get("place") == 1 and "source_entity_id" in entry.data
        if not place and entry.data.get("location_pilot") != 1:
            return self.async_abort(reason="reconfigure_not_supported")
        if place:
            if entry.data["source_entity_id"] != "zone.home":
                return await self._choose_source(user_input, entry)
            self._editing = entry
            self._selected_source = "zone.home"
            return await self.async_step_choose_stations(user_input)
        errors = {}
        if user_input is not None:
            if (overrides := self._overrides(user_input)) is not None:
                return self._save_location(entry, overrides, entry.unique_id)
            errors["base"] = "unsupported_station"
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(self._override_schema(entry.data)),
            errors=errors,
        )

    async def async_step_alerts(self, user_input=None):
        await self.async_set_unique_id("cap_pilot_iceland")
        self._abort_if_unique_id_configured()
        return self._alerts_form("alerts", user_input)

    def _alerts_form(self, step, user_input, entry=None):
        previous = entry.options if entry else {}
        language = entry.data["language"] if entry else "en"
        if user_input is not None:
            locations = list(dict.fromkeys(user_input.get(ALERT_LOCATIONS, [])))
            data = {"cap_pilot": 1, "language": user_input["language"]}
            options = {ALERT_LOCATIONS: locations}
            if (legacy := previous.get(ALERT_PERSON)) in locations:
                options[ALERT_PERSON] = legacy
            if entry is not None:
                return self.async_update_reload_and_abort(
                    entry,
                    data=data,
                    options=options,
                    reload_even_if_entry_is_unchanged=False,
                )
            return self.async_create_entry(
                title="Iceland weather alerts", data=data, options=options
            )
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required("language", default=language): vol.In(
                            ["en", "is"]
                        ),
                        vol.Optional(ALERT_LOCATIONS): EntitySelector(
                            EntitySelectorConfig(
                                domain=["person", "zone"], multiple=True
                            )
                        ),
                    }
                ),
                {ALERT_LOCATIONS: list(alert_targets(previous)), "language": language},
            ),
        )


class ConfigFlow(WeatherFlow, config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = CONFIG_VERSION

    @classmethod
    def async_supports_options_flow(cls, config_entry):
        return any(
            config_entry.data.get(key) == 1
            for key in (WEATHER_GROUP_ID, "place", "location_pilot", "forecast_pilot")
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ForecastOptionsFlow()

    async def async_step_user(self, user_input=None):
        lookup = self.hass.config_entries.async_entry_for_domain_unique_id
        menu = (
            ["existing_weather"]
            if lookup(DOMAIN, WEATHER_GROUP_ID)
            else list(PLACE_MENU)
        )
        if not lookup(DOMAIN, "cap_pilot_iceland"):
            menu.append("alerts")
        if menu == ["existing_weather"]:
            return self.async_abort(reason="use_add_location")
        return self.async_show_menu(step_id="user", menu_options=menu)

    async def async_step_existing_weather(self, user_input=None):
        return self.async_abort(reason="use_add_location")

    @classmethod
    def async_get_supported_subentry_types(cls, config_entry):
        if config_entry.data.get(WEATHER_GROUP_ID) == 1:
            return {LOCATION_SUBENTRY: LocationSubentryFlow}
        return {}

    async def _finish_places(self, places):
        if self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, WEATHER_GROUP_ID
        ):
            return self.async_abort(reason="use_add_location")
        subentries = [
            {
                "subentry_type": LOCATION_SUBENTRY,
                "unique_id": uid,
                "title": title,
                "data": data,
            }
            for uid, title, data in places
            if not self._known_location(uid)
        ]
        if not subentries:
            return self.async_abort(reason="already_configured")
        await self.async_set_unique_id(WEATHER_GROUP_ID)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title="Vedur.is Weather", data={WEATHER_GROUP_ID: 1}, subentries=subentries
        )

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        if entry.data.get("cap_pilot") == 1:
            return await self.async_step_reconfigure_alerts(user_input)
        return await self._reconfigure_location(entry, user_input)

    async def async_step_reconfigure_alerts(self, user_input=None):
        return self._alerts_form(
            "reconfigure_alerts", user_input, self._get_reconfigure_entry()
        )

    def _save_location(self, entry, updates, unique_id, **kwargs):
        if entry.state is ConfigEntryState.LOADED:
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, **updates}, unique_id=unique_id, **kwargs
            )
            entry.runtime_data.apply_station_overrides()
            return self.async_abort(reason="reconfigure_successful")
        return self.async_update_reload_and_abort(
            entry, data_updates=updates, unique_id=unique_id, **kwargs
        )


class ForecastOptionsFlow(config_entries.OptionsFlow):
    """Manage the optional daily forecast for all locations in this entry."""

    async def async_step_init(self, user_input=None):
        if not ConfigFlow.async_supports_options_flow(self.config_entry):
            return self.async_abort(reason="not_weather_entry")
        if user_input is not None:
            return self.async_create_entry(
                data={
                    **self.config_entry.options,
                    CONF_DAILY_FORECAST: user_input[CONF_DAILY_FORECAST],
                }
            )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_DAILY_FORECAST,
                        default=self.config_entry.options.get(CONF_DAILY_FORECAST, False),
                    ): BooleanSelector(),
                }
            ),
        )


class LocationSubentryFlow(WeatherFlow, config_entries.ConfigSubentryFlow):
    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=PLACE_MENU)

    async def _finish_places(self, places):
        entry = self._get_entry()
        pending = [
            (uid, title, data)
            for uid, title, data in places
            if not self._known_location(uid)
        ]
        if not pending:
            return self.async_abort(reason="already_configured")
        uid, title, data = pending[0]
        # HA completes one subentry per flow; add the rest to the same parent.
        for extra_uid, extra_title, extra_data in pending[1:]:
            self.hass.config_entries.async_add_subentry(
                entry,
                ConfigSubentry(
                    data=MappingProxyType(extra_data),
                    subentry_type=LOCATION_SUBENTRY,
                    title=extra_title,
                    unique_id=extra_uid,
                ),
            )
        if len(pending) > 1:
            return self.async_create_entry(
                title=title,
                data=data,
                unique_id=uid,
                description="additional_locations",
                description_placeholders={
                    "locations": ", ".join(name for _, name, _ in pending[1:])
                },
            )
        return self.async_create_entry(title=title, data=data, unique_id=uid)

    async def async_step_reconfigure(self, user_input=None):
        return await self._reconfigure_location(
            self._get_reconfigure_subentry(), user_input
        )

    def _save_location(self, subentry, updates, unique_id, **kwargs):
        return self.async_update_and_abort(
            self._get_entry(),
            subentry,
            data_updates=updates,
            unique_id=unique_id,
            **kwargs,
        )
