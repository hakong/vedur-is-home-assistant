"""Set up station measurements, hourly forecasts, locations and weather alerts."""

from types import MappingProxyType

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.helpers.aiohttp_client import async_get_clientsession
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
from .api import ApiError, OfficialApi
from .cap_location import ALERT_PERSON
from .const import DOMAIN, LOCATION_SUBENTRY, WEATHER_GROUP_ID
from .directory import encode_fixed_products, fixed_products, fixed_sites
from .location import LIMIT_KM, coordinates, distance_km
from .location_runtime import OVERRIDES, source_location, valid_source
from .place_search import PlaceSearch
from .stations import (
    FIXED_FORECAST_STATIONS,
    FORECAST_STATIONS,
    PILOT_STATIONS,
    RAIN_STATIONS,
    SYNOP_STATIONS,
)

PLACE_MENU = (
    "home_people",
    "place_location",
    "place_station",
    "search_place",
    "pick_on_map",
)


class WeatherFlow:
    _nearby_position = None
    _search_results = ()

    def _known_location(self, uid):
        return any(
            entry.unique_id == uid
            or any(sub.unique_id == uid for sub in entry.subentries.values())
            for entry in self.hass.config_entries.async_entries(DOMAIN)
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
        errors = {}
        if user_input is not None:
            selected = user_input.get("station_ids", [])
            if not selected or not all(
                sid in {str(k) for k in stations} for sid in selected
            ):
                errors["station_ids"] = "unsupported_station"
            else:
                return await self._finish_places(
                    (
                        f"place_station_{sid}",
                        stations[sid].name,
                        {
                            "place": 1,
                            "station_id": sid,
                            "products": encode_fixed_products(
                                products[sid]
                            ),
                        },
                    )
                    for sid in dict.fromkeys(map(int, selected))
                )
        if not stations:
            errors["base"] = "cannot_connect"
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
            if site.owner:
                label += f" - {site.owner}"
            if point:
                label = f"{distance_km(point, site.location):05.1f} km - {label}"
            options.append({"value": str(sid), "label": label})
        return self.async_show_form(
            step_id="place_station",
            data_schema=vol.Schema(
                {
                    vol.Required("station_ids", default=[]): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=SelectSelectorMode.DROPDOWN,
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

    async def async_step_search_place(self, user_input=None):
        errors = {}
        query = ""
        if user_input is not None:
            query = user_input["query"]
            shared = self.hass.data.setdefault(DOMAIN, {})
            if "place_search" not in shared:
                shared["place_search"] = PlaceSearch(async_get_clientsession(self.hass))
            try:
                self._search_results = await shared["place_search"].search(query)
            except ApiError:
                errors["query"] = "place_search_unavailable"
            else:
                if len(self._search_results) == 1:
                    self._nearby_position = self._search_results[0][1]
                    return await self.async_step_pick_on_map()
                if self._search_results:
                    return await self.async_step_search_result()
                errors["query"] = "no_matching_places"
        return self.async_show_form(
            step_id="search_place",
            data_schema=vol.Schema({vol.Required("query", default=query): str}),
            errors=errors,
        )

    async def async_step_search_result(self, user_input=None):
        if user_input is not None:
            self._nearby_position = self._search_results[int(user_input["place"])][1]
            return await self.async_step_pick_on_map()
        return self.async_show_form(
            step_id="search_result",
            data_schema=vol.Schema(
                {
                    vol.Required("place"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                {"value": str(index), "label": label}
                                for index, (label, _) in enumerate(self._search_results)
                            ]
                        )
                    )
                }
            ),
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
                return await self._finish_places(
                    [
                        (
                            f"location_pilot_{source}",
                            self._source_name(source),
                            self._source_data(source, overrides),
                        )
                    ]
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

    async def _reconfigure_location(self, entry, user_input):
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
                    if self._known_location(f"location_pilot_{source}"):
                        return self.async_abort(reason="already_configured")
                    updates.update(
                        source_entity_id=source,
                        source_identity=entry.data.get("source_identity", original),
                    )
                unique_id = (
                    f"location_pilot_{source}"
                    if source != original
                    else entry.unique_id
                )
                return self._save_location(entry, updates, unique_id)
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
        return self._alerts_form("alerts", user_input)

    def _alerts_form(self, step, user_input, entry=None):
        values = {**entry.data, **entry.options} if entry else {"language": "en"}
        if user_input is not None:
            person = user_input.get(ALERT_PERSON)
            data = {"cap_pilot": 1, "language": user_input["language"]}
            options = {ALERT_PERSON: person} if person else {}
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
                        vol.Required("language", default=values["language"]): vol.In(
                            ["en", "is"]
                        ),
                        vol.Optional(ALERT_PERSON): EntitySelector(
                            EntitySelectorConfig(domain="person")
                        ),
                    }
                ),
                values,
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


class ConfigFlow(WeatherFlow, config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(
            step_id="user", menu_options=[*PLACE_MENU, "alerts"]
        )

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

    def _save_location(self, entry, updates, unique_id):
        if entry.state is ConfigEntryState.LOADED:
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, **updates}, unique_id=unique_id
            )
            entry.runtime_data.apply_station_overrides()
            return self.async_abort(reason="reconfigure_successful")
        return self.async_update_reload_and_abort(
            entry, data_updates=updates, unique_id=unique_id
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
        return self.async_create_entry(title=title, data=data, unique_id=uid)

    async def async_step_reconfigure(self, user_input=None):
        return await self._reconfigure_location(
            self._get_reconfigure_subentry(), user_input
        )

    def _save_location(self, subentry, updates, unique_id):
        return self.async_update_and_abort(
            self._get_entry(), subentry, data_updates=updates, unique_id=unique_id
        )
