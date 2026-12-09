"""A location owns nearby product leases, never values from a previous location."""

import asyncio
from dataclasses import replace
from datetime import timedelta

from homeassistant.const import EVENT_HOMEASSISTANT_STOP, EVENT_STATE_CHANGED
from homeassistant.core import callback, valid_entity_id
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval

from .api import ApiError
from .const import DOMAIN
from .directory import (
    FIXED_PRODUCTS,
    SAME_SITE_KM,
    decode_fixed_products,
    encode_fixed_products,
    fixed_products,
    matching_site,
)
from .location import (
    FORECASTS,
    LIMIT_KM,
    MAX_FALLBACK_EXTRA_KM,
    OBSERVATIONS,
    Candidate,
    LocationBinding,
    distance_km,
    resolve_location,
    select_station,
)
from .rain import RAIN
from .stations import FORECAST_STATIONS, PILOT_STATIONS

PRODUCTS = {OBSERVATIONS: PILOT_STATIONS, FORECASTS: FORECAST_STATIONS}
OVERRIDES = {OBSERVATIONS: "observation_override", FORECASTS: "forecast_override"}
MAX_NEARBY_CANDIDATES = 3


def valid_source(source):
    return (
        isinstance(source, str)
        and valid_entity_id(source)
        and (
            source == "zone.home"
            or source.split(".")[0] in {"person", "device_tracker"}
        )
    )


def source_location(hass, source):
    state = hass.states.get(source)
    if state is None:
        return None
    zones = (
        {
            s.entity_id: dict(s.attributes)
            for s in hass.states.async_all("zone")
            if s.state not in {"unknown", "unavailable"}
        }
        if source.startswith("person.")
        else None
    )
    return resolve_location(state.state, dict(state.attributes), zones)


def validate_entry(data):
    if type(data.get("place")) is int and data["place"] == 1:
        if "station_id" in data:
            if (
                set(data) - {"place", "station_id", "products"}
                or type(data["station_id"]) is not int
                or data["station_id"] <= 0
            ):
                return False
            if "products" in data:
                try:
                    rows = decode_fixed_products(data["products"])
                except ValueError:
                    return False
                return any(
                    c.station_id == data["station_id"]
                    for items in rows.values()
                    for c in items
                )
            return True
        fields = {"place", "source_entity_id", *OVERRIDES.values()}
        return (
            fields <= data.keys() <= fields | {"source_identity"}
            and valid_source(data["source_entity_id"])
            and isinstance(data.get("source_identity", data["source_entity_id"]), str)
            and bool(data.get("source_identity", data["source_entity_id"]))
            and all(
                data[key] is None or (type(data[key]) is int and data[key] > 0)
                for key in OVERRIDES.values()
            )
        )
    return (
        set(data)
        == {
            "location_pilot",
            "source_entity_id",
            "observation_override",
            "forecast_override",
        }
        and type(data["location_pilot"]) is int
        and data["location_pilot"] == 1
        and valid_source(data["source_entity_id"])
        and all(
            value is None or (type(value) is int and value in stations)
            for value, stations in (
                (data["observation_override"], PILOT_STATIONS),
                (data["forecast_override"], FORECAST_STATIONS),
            )
        )
    )


class LocationRuntime:
    def __init__(self, hass, entry, pool, subentry=None):
        self.hass, self.entry, self.pool = hass, entry, pool
        self.subentry = subentry
        self.settings = subentry if subentry is not None else entry
        data = self.settings.data
        self.discovered = data.get("place") == 1
        self.fixed = data.get("station_id") if self.discovered else None
        self.source = data.get("source_entity_id")
        self.identity = (
            f"station_{self.fixed}"
            if self.fixed
            else data.get("source_identity", self.source)
        )
        self.moving_rain = self.discovered and not self.fixed
        self.products = (
            FIXED_PRODUCTS
            if self.fixed
            else ((*PRODUCTS, RAIN) if self.moving_rain else tuple(PRODUCTS))
        )
        self._rain_instrument = None
        self._catalogue = (
            decode_fixed_products(data["products"])
            if self.fixed and "products" in data
            else {p: [] for p in self.products}
        )
        self.overrides = self._read_overrides()
        self.bindings = {p: LocationBinding(p) for p in self.products}
        self.listeners = set()
        self.location = None
        self._leases, self._unsubscribers, self._pending = {}, {}, {}
        self._work = set()
        self._wanted = set()
        self._stopped = False
        self._stop_task = None
        self._source_listener = None
        self._shutdown_listener = None
        self._directory_listener = None
        self._directory_work = None
        self._shortlists = self._catalogue.copy()
        self._publish()

    def subscribe(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    def station_listed(self, product):
        return bool(self._catalogue[product]) or (
            self.fixed is not None
            and product == RAIN
            and self.coordinator(RAIN) is not None
        )

    @property
    def device_identifier(self):
        return DOMAIN, f"location_{self.identity}"

    def station_owner(self, station_id):
        return self.pool.observation_api.station_owners.get(station_id)

    def _read_overrides(self):
        if self.fixed:
            return {
                p: rows[0].station_id if rows else self.fixed
                for p, rows in self._catalogue.items()
            }
        return {
            RAIN: None,
            **{product: self.settings.data[key] for product, key in OVERRIDES.items()},
        }

    @callback
    def apply_station_overrides(self):
        """Reselect stations without discarding still-eligible products."""
        overrides = self._read_overrides()
        source = self.settings.data["source_entity_id"]
        if overrides != self.overrides or source != self.source:
            self.source = source
            self.overrides = overrides
            self._resolve(force=True)

    def _task(self, coro):
        # Cleanup must outlive cancellation of an entry's startup task.
        task = self.hass.async_create_background_task(
            coro, "Vedur location work", eager_start=False
        )
        self._work.add(task)
        task.add_done_callback(self._work.discard)
        return task

    async def start(self):
        if self.discovered:
            if not self.fixed or not any(self._catalogue.values()):
                await self._refresh_directory()
            if self.subentry is None and not any(self._catalogue.values()):
                raise ConfigEntryNotReady("No station inventory available")
            self._directory_listener = async_track_time_interval(
                self.hass, self._check_directory, timedelta(minutes=5)
            )
        else:
            await self._load_legacy_catalogue()
        if not self.fixed:
            self._source_listener = self.hass.bus.async_listen(
                EVENT_STATE_CHANGED, self._source_changed
            )
        self._shutdown_listener = self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._ha_stopping
        )
        self._resolve()
        if self.fixed and self.discovered:
            self._check_directory(None)

    async def _load_legacy_catalogue(self):
        try:
            positions = await self.pool.observation_api.catalogue()
        except ApiError as err:
            raise ConfigEntryNotReady(f"Station catalogue: {err.reason}") from err
        self._catalogue = {
            product: [
                Candidate(sid, product, name, position, True, False)
                for sid, name in stations.items()
                if (position := positions.get(("sj", sid))) is not None
            ]
            for product, stations in PRODUCTS.items()
        }

    @callback
    def _check_directory(self, _now):
        if self._directory_work is None or self._directory_work.done():
            self._directory_work = self._task(self._refresh_directory())

    async def _refresh_directory(self):
        rows, failed = await self.pool.directory.discover(
            fixed=bool(self.fixed), include_rain=self.moving_rain
        )
        if self._stopped or (
            self.subentry and self.subentry.subentry_id not in self.entry.subentries
        ):
            return
        owner_updated = False
        if self.fixed:
            rows = fixed_products(rows, self.fixed)
            # Existing fixed devices can start from saved station metadata.
            if owner := self.station_owner(self.fixed):
                registry = dr.async_get(self.hass)
                device = next(
                    (
                        device
                        for device in dr.async_entries_for_config_entry(
                            registry, self.entry.entry_id
                        )
                        if self.device_identifier in device.identifiers
                    ),
                    None,
                )
                if device and device.manufacturer != owner:
                    registry.async_update_device(device.id, manufacturer=owner)
                    owner_updated = True
        # Once bound, a fixed product is checked directly. Map markers can come
        # and go without changing the identity or freshness of its readings.
        updated = {
            p: self._catalogue[p]
            if p in failed or (self.fixed and self._catalogue[p])
            else items
            for p, items in rows.items()
        }
        if updated != self._catalogue:
            self._catalogue = updated
            if self.fixed:
                self.overrides = self._read_overrides()
                data = {
                    **self.settings.data,
                    "products": encode_fixed_products(updated),
                }
                if self.subentry is None:
                    self.hass.config_entries.async_update_entry(self.entry, data=data)
                else:
                    self.hass.config_entries.async_update_subentry(
                        self.entry, self.subentry, data=data
                    )
            self._resolve(force=True)
        elif owner_updated:
            self._publish()

    async def _ha_stopping(self, _event):
        self._shutdown_listener = None
        await self.stop()

    @callback
    def _source_changed(self, event):
        entity_id = event.data.get("entity_id", "")
        if entity_id == self.source or (
            self.source.startswith("person.") and entity_id.startswith("zone.")
        ):
            self._resolve()

    def _read_location(self):
        if self.fixed:
            anchor = next(
                (
                    item
                    for items in self._catalogue.values()
                    for item in items
                    if item.station_id == self.fixed
                ),
                None,
            )
            if anchor is not None:
                return anchor.location
            return next(
                (items[0].location for items in self._catalogue.values() if items),
                None,
            )
        return source_location(self.hass, self.source)

    def _eligible_keys(self):
        if self.fixed:
            self._rain_instrument = None
        self._shortlists = {p: [] for p in self.products}
        if self.location is None:
            return set()
        keys = set()
        for product, candidates in self._catalogue.items():
            if product == RAIN and self.moving_rain:
                continue
            ranked = sorted(
                (distance_km(self.location, c.location), c.station_id, c)
                for c in candidates
            )
            override = self.overrides[product]
            choices = self._shortlists[product]
            for distance, sid, candidate in ranked:
                if not choices or sid == override:
                    choices.append(candidate)
                if distance > self._limit(product):
                    continue
                if override is not None:
                    eligible = sid == override
                else:
                    eligible = distance - ranked[0][0] <= MAX_FALLBACK_EXTRA_KM
                if eligible:
                    keys.add((product, sid))
                    if candidate not in choices:
                        choices.append(candidate)
                    if self.discovered and len(choices) >= MAX_NEARBY_CANDIDATES:
                        break
        if self.fixed and not self._catalogue[RAIN] and self._catalogue[OBSERVATIONS]:
            station = self._catalogue[OBSERVATIONS][0]
            self._rain_instrument = station.station_id
            self._shortlists[RAIN] = [replace(station, product=RAIN)]
            keys.add((RAIN, station.station_id))
        return keys

    def _limit(self, product):
        if product == RAIN and self.moving_rain:
            return LIMIT_KM[OBSERVATIONS] + SAME_SITE_KM
        # Allow small differences in coordinates across directories for a fixed ID.
        return 1.0 if product == RAIN else LIMIT_KM[product]

    @callback
    def _resolve(self, *, force=False):
        if self._stopped:
            return
        location = self._read_location()
        if (
            not force
            and location == self.location
            and all(b.selection is not None for b in self.bindings.values())
        ):
            return
        self.location = location
        self._wanted = self._eligible_keys()
        self._publish()

    def _sync_requests(self):
        for key in set(self._pending) - self._wanted:
            self._pending.pop(key).cancel()
        for key in set(self._leases) - self._wanted:
            self._unsubscribers.pop(key)()
            lease = self._leases.pop(key)
            self._task(lease.release())
        for key in sorted(self._wanted - self._leases.keys() - self._pending.keys()):
            self._pending[key] = self._task(self._acquire(key))

    def _choose_rain_station(self):
        # Rain has its own expiry and can remain available during an AWS gap,
        # but only at an eligible instrument for this location.
        observed = self._selection(OBSERVATIONS).station or next(
            (
                site
                for site in self._shortlists[OBSERVATIONS]
                if (OBSERVATIONS, site.station_id) in self._wanted
            ),
            None,
        )
        self._rain_instrument = observed.station_id if observed else None
        candidate = matching_site(observed, self._catalogue[RAIN]) if observed else None
        if observed and (
            candidate is None
            or distance_km(observed.location, candidate.location) > SAME_SITE_KM
        ):
            candidate = replace(observed, product=RAIN)
        self._shortlists[RAIN] = [candidate] if candidate else []
        self._wanted = {key for key in self._wanted if key[0] != RAIN}
        if candidate:
            self._wanted.add((RAIN, candidate.station_id))

    async def _acquire(self, key):
        lease = None
        try:
            lease = await self.pool.acquire(*key)
            if (
                self._stopped
                or key not in self._wanted
                or self._pending.get(key) is not asyncio.current_task()
            ):
                return
            self._leases[key] = lease
            self._unsubscribers[key] = lease.coordinator.subscribe(self._publish)
            lease = None
            self._publish()
        finally:
            if self._pending.get(key) is asyncio.current_task():
                self._pending.pop(key)
            if lease is not None:
                await lease.release()

    def _selection(self, product):
        candidates = []
        preferred = set()
        for candidate in self._shortlists[product]:
            lease = self._leases.get((product, candidate.station_id))
            usable = False
            if lease:
                c = lease.coordinator
                if product == FORECASTS:
                    usable = c.view.status in {"available", "retained"}
                elif product == OBSERVATIONS and self.discovered:
                    now, mono = c.now(), c.monotonic()
                    if c.states["temperature"].status(now, mono) in {
                        "current",
                        "retained",
                    }:
                        preferred.add(candidate.station_id)
                        usable = True
                    else:
                        usable = any(
                            state.status(now, mono) in {"current", "retained"}
                            for state in c.states.values()
                        )
                else:
                    usable = c.status in {"current", "retained"}
                    if usable and product == RAIN and self._rain_instrument is not None:
                        usable = (
                            dict(c.state.sample.source_context).get(
                                "measurement_station_id"
                            )
                            == self._rain_instrument
                        )
            candidates.append(replace(candidate, usable=usable))
        return select_station(
            self.location,
            candidates,
            product,
            override=self._rain_instrument
            if (product == RAIN and self.fixed and self._rain_instrument is not None)
            else self.overrides[product],
            limit=self._limit(product),
            preferred=preferred,
        )

    @callback
    def _publish(self):
        if self._stopped:
            return
        if self.moving_rain:
            self._choose_rain_station()
        self._sync_requests()
        for product, binding in self.bindings.items():
            binding.update(self.location, self._selection(product))
        for listener in tuple(self.listeners):
            listener()

    def coordinator(self, product):
        # Recheck freshness at read time, even before the next timer callback.
        if self._stopped:
            return None
        selection = self._selection(product)
        lease = self._leases.get(selection.request_key)
        return lease.coordinator if lease else None

    def attributes(self, product):
        selection = self._selection(product)
        station = selection.station
        return {
            "source_entity_id": self.source,
            "source_product": product,
            "selection_reason": selection.reason,
            "station_id": station.station_id if station else None,
            "station_name": station.name if station else None,
            "station_owner": (self.station_owner(station.station_id) or station.owner)
            if station
            else None,
            "station_distance_km": round(selection.distance_km, 2) if station else None,
            "nearest_station_id": selection.nearest_station_id,
            "nearest_station_distance_km": round(selection.nearest_distance_km, 2)
            if selection.nearest_distance_km is not None
            else None,
            "candidate_statuses": {
                **{str(sid): "waiting" for p, sid in self._wanted if p == product},
                **{
                    str(sid): (
                        lease.coordinator.status
                        if product != FORECASTS
                        else lease.coordinator.view.status
                    )
                    for (p, sid), lease in self._leases.items()
                    if p == product
                },
            },
            "candidate_last_results": {
                str(sid): (
                    lease.coordinator.state.latest_result
                    if product != FORECASTS
                    else lease.coordinator.view.last_result
                )
                for (p, sid), lease in self._leases.items()
                if p == product
            },
        }

    def rain_attributes(self):
        if not (candidates := self._shortlists[RAIN]):
            return {
                "data_status": (
                    "no_observation_station"
                    if self.moving_rain and self._rain_instrument is None
                    else "no_rain_station"
                )
            }
        station = candidates[0]
        attrs = {
            "source_product": RAIN,
            "station_id": station.station_id,
            "station_name": station.name,
            "data_status": "waiting",
        }
        if lease := self._leases.get((RAIN, station.station_id)):
            attrs.update(lease.coordinator.attributes)
        if self._rain_instrument is not None:
            attrs["expected_measurement_station_id"] = self._rain_instrument
            if attrs["data_status"] in {"current", "retained"} and (
                attrs.get("measurement_station_id") != self._rain_instrument
            ):
                attrs["data_status"] = "station_mismatch"
        return attrs

    async def stop(self):
        if self._stop_task is None:
            self._stopped = True
            if self._shutdown_listener:
                self._shutdown_listener()
                self._shutdown_listener = None
            if self._source_listener:
                self._source_listener()
                self._source_listener = None
            if self._directory_listener:
                self._directory_listener()
                self._directory_listener = None
            if self._directory_work and not self._directory_work.done():
                self._directory_work.cancel()
            # An unload/setup caller may be cancelled while leases are closing.
            # Own cleanup independently, and let later callers join the same work.
            self._stop_task = self.hass.async_create_background_task(
                self._finish_stop(), "Vedur location stop", eager_start=False
            )
        await asyncio.shield(self._stop_task)

    async def _finish_stop(self):
        for task in self._pending.values():
            task.cancel()
        if self._work:
            await asyncio.gather(*tuple(self._work), return_exceptions=True)
        for unsubscribe in self._unsubscribers.values():
            unsubscribe()
        self._unsubscribers.clear()
        leases, self._leases = self._leases, {}
        await asyncio.gather(*(lease.release() for lease in leases.values()))
        self.listeners.clear()
