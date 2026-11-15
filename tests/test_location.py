"""Public-coordinate geometry plus synthetic availability/movement, not live GPS."""

import json
import unittest
from dataclasses import replace
from pathlib import Path

try:
    from custom_components.vedur_is.location import (
        FORECASTS,
        OBSERVATIONS,
        Candidate,
        Coordinates,
        LocationBinding,
        coordinates,
        distance_km,
        resolve_location,
        select_station,
    )
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = json.loads((ROOT / "research/stations.json").read_text())
PUBLIC = json.loads((ROOT / "research/public_locations.json").read_text())


@unittest.skipUnless(HA_AVAILABLE, "Use the pinned HA image")
class LocationTests(unittest.TestCase):
    def setUp(self):
        self.home = Coordinates(64.072, -21.91)
        self.near = Candidate(1, OBSERVATIONS, "Near", self.home, True, True)
        self.next = Candidate(
            2, OBSERVATIONS, "Nearby", Coordinates(64.08, -21.91), True, True
        )

    def test_invalid_coordinates_never_default_to_zero(self):
        for attrs in (
            {},
            {"latitude": 64},
            {"latitude": True, "longitude": 0},
            {"latitude": "64", "longitude": 0},
            {"latitude": float("nan"), "longitude": 0},
            {"latitude": 91, "longitude": 0},
            {"latitude": 0, "longitude": 181},
            {"latitude": 10**500, "longitude": 0},
        ):
            self.assertIsNone(coordinates(attrs))
        self.assertEqual(
            coordinates({"latitude": 0, "longitude": 0}), Coordinates(0, 0)
        )

    def test_trackers_do_not_guess_zones_and_unavailable_clears_old_coordinates(self):
        attrs = {"latitude": 64, "longitude": -21}
        self.assertEqual(resolve_location("not_home", attrs), Coordinates(64, -21))
        for state in ("unavailable", "unknown", None):
            self.assertIsNone(resolve_location(state, attrs))
        self.assertIsNone(resolve_location("home", {}))

    def test_person_zone_fallback_is_unambiguous_and_direct_coordinates_win(self):
        zones = {
            "zone.home": {"latitude": 64, "longitude": -21},
            "zone.work": {"latitude": 65, "longitude": -20, "friendly_name": "Work"},
        }
        self.assertEqual(resolve_location("home", {}, zones), Coordinates(64, -21))
        self.assertEqual(resolve_location("Work", {}, zones), Coordinates(65, -20))
        self.assertEqual(resolve_location("zone.work", {}, zones), Coordinates(65, -20))
        self.assertEqual(
            resolve_location("Work", {"latitude": 63, "longitude": -22}, zones),
            Coordinates(63, -22),
        )
        self.assertIsNone(resolve_location("Work", {"latitude": None}, zones))
        zones["zone.another"] = zones["zone.work"]
        self.assertIsNone(resolve_location("Work", {}, zones))

    def test_captured_public_station_coordinates_rank_urridaholt_and_akureyri(self):
        candidates = [
            Candidate(
                r["station_id"],
                OBSERVATIONS,
                r["name"],
                Coordinates(r["latitude"], r["longitude"]),
                True,
                True,
            )
            for r in CATALOGUE
            if r["station_id"] in {1474, 31475, 3470, 3229}
        ]
        result = select_station(self.home, candidates, OBSERVATIONS)
        self.assertEqual(result.station.station_id, 1474)
        self.assertLess(result.distance_km, 0.2)
        akureyri = next(p for p in PUBLIC if p["name"] == "Akureyri example")
        result = select_station(coordinates(akureyri), candidates, OBSERVATIONS)
        self.assertEqual(result.station.station_id, 3470)
        self.assertLess(result.distance_km, 1)

    def test_reviewed_capability_not_map_membership(self):
        result = select_station(
            self.home, [replace(self.near, reviewed=False), self.next], OBSERVATIONS
        )
        self.assertEqual(result.station.station_id, 2)
        self.assertEqual(result.reason, "nearest")
        self.assertEqual(
            select_station(self.home, [], OBSERVATIONS).reason, "no_reviewed_candidate"
        )

    def test_nearby_fallback_is_bounded_and_explicit(self):
        result = select_station(
            self.home, [replace(self.near, usable=False), self.next], OBSERVATIONS
        )
        self.assertEqual(result.station.station_id, 2)
        self.assertEqual(result.nearest_station_id, 1)
        self.assertEqual(result.reason, "nearby_fallback")
        far = replace(self.next, location=Coordinates(64.12, -21.91))
        self.assertEqual(
            select_station(
                self.home, [replace(self.near, usable=False), far], OBSERVATIONS
            ).reason,
            "no_usable_nearby_candidate",
        )

    def test_absolute_distance_cap_and_forecasts_separate(self):
        far = replace(self.near, location=Coordinates(64.2, -21.91))
        self.assertEqual(
            select_station(self.home, [far], OBSERVATIONS).reason, "out_of_range"
        )
        forecast = replace(far, product=FORECASTS)
        self.assertEqual(
            select_station(self.home, [far, forecast], FORECASTS).station, forecast
        )
        self.assertIsNone(select_station(self.home, [forecast], OBSERVATIONS).station)

    def test_override_never_silently_falls_back(self):
        candidates = [self.near, replace(self.next, usable=False)]
        self.assertEqual(
            select_station(self.home, candidates, OBSERVATIONS, override=2).reason,
            "override_unavailable",
        )
        for invalid in (True, "1", 99):
            self.assertEqual(
                select_station(
                    self.home, candidates, OBSERVATIONS, override=invalid
                ).reason,
                "invalid_override",
            )
        self.assertEqual(
            select_station(
                Coordinates(65, -18), candidates, OBSERVATIONS, override=1
            ).reason,
            "override_out_of_range",
        )
        self.assertEqual(
            select_station(self.home, candidates, OBSERVATIONS, override=1).reason,
            "override",
        )

    def test_identical_distance_ties_and_conflicts_are_deterministic(self):
        second = replace(self.near, station_id=2)
        self.assertEqual(
            select_station(
                self.home, [second, self.near], OBSERVATIONS
            ).station.station_id,
            1,
        )
        self.assertEqual(
            select_station(
                self.home, [self.near, self.near], OBSERVATIONS
            ).station.station_id,
            1,
        )
        self.assertEqual(
            select_station(
                self.home, [self.near, replace(self.near, usable=False)], OBSERVATIONS
            ).reason,
            "conflicting_catalogue",
        )

    def test_missing_location_cannot_select_even_with_override(self):
        self.assertEqual(
            select_station(None, [self.near], OBSERVATIONS, override=1).reason,
            "invalid_location",
        )
        self.assertIsNone(
            select_station(Coordinates(0, 0), [self.near], OBSERVATIONS).station
        )

    def test_station_product_request_keys_allow_sharing_without_mixing(self):
        first = select_station(self.home, [self.near], OBSERVATIONS)
        second = select_station(self.next.location, [self.near], OBSERVATIONS)
        self.assertEqual(first.request_key, second.request_key)
        forecast = select_station(
            self.home, [replace(self.near, product=FORECASTS)], FORECASTS
        )
        self.assertNotEqual(first.request_key, forecast.request_key)

    def test_movement_same_station_still_invalidates_prior_location_completion(self):
        binding = LocationBinding(OBSERVATIONS)
        first = select_station(self.home, [self.near], OBSERVATIONS)
        revision = binding.update(self.home, first)
        self.assertTrue(binding.accepts(revision, OBSERVATIONS, 1))
        self.assertEqual(binding.update(self.home, first), revision)
        second = select_station(self.next.location, [self.near], OBSERVATIONS)
        binding.update(self.next.location, second)
        self.assertFalse(binding.accepts(revision, OBSERVATIONS, 1))
        binding.update(self.home, first)
        self.assertFalse(binding.accepts(revision, OBSERVATIONS, 1))

    def test_missing_location_station_failure_and_wrong_product_reject_old_result(self):
        binding = LocationBinding(OBSERVATIONS)
        revision = binding.update(
            self.home, select_station(self.home, [self.near], OBSERVATIONS)
        )
        self.assertFalse(binding.accepts(revision, FORECASTS, 1))
        self.assertFalse(binding.accepts(revision, OBSERVATIONS, 2))
        binding.update(None, select_station(None, [self.near], OBSERVATIONS))
        self.assertFalse(binding.accepts(revision, OBSERVATIONS, 1))
        current = binding.update(
            self.home,
            select_station(self.home, [replace(self.near, usable=False)], OBSERVATIONS),
        )
        self.assertFalse(binding.accepts(current, OBSERVATIONS, 1))

    def test_distance_handles_identical_antipodal_and_dateline_points(self):
        self.assertEqual(distance_km(self.home, self.home), 0)
        self.assertAlmostEqual(
            distance_km(Coordinates(0, 0), Coordinates(0, 180)), 20015.1144, places=3
        )
        self.assertLess(distance_km(Coordinates(0, 179.99), Coordinates(0, -179.99)), 3)
