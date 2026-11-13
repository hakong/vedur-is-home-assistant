"""Synthetic checks for offline geometry and source comparisons."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research.source_study import (
    catalogues,
    coordinates,
    distance_km,
    location_rows,
    main,
    sensitivity_rows,
)


def metadata():
    station = {
        "station": 1,
        "type": "sj",
        "name": "A",
        "lat": 64,
        "lon": -22,
        "ele": 40,
    }
    feature = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-22, 64]},
        "properties": {"station": {"id": 1, "name": "A"}},
    }
    return {
        "metadata_/stations?active=true": [{"request": 1, "payload": [station]}],
        "gott_map_observation": [{"request": 2, "payload": {"features": [feature]}}],
        "gott_map_forecast": [{"request": 3, "payload": {"features": [feature]}}],
    }


class SourceStudyTests(unittest.TestCase):
    def test_distance_units_and_symmetry(self):
        self.assertEqual(distance_km((64, -22), (64, -22)), 0)
        self.assertAlmostEqual(distance_km((0, 0), (1, 0)), 111.195, places=3)
        self.assertAlmostEqual(
            distance_km((64, -22), (65, -18)), distance_km((65, -18), (64, -22))
        )

    def test_invalid_coordinates_are_not_zero_or_coerced(self):
        for point in [
            (None, -22),
            (True, -22),
            ("64", -22),
            (91, 0),
            (64, -181),
            (float("nan"), 0),
            (0, float("inf")),
        ]:
            with self.subTest(point=point), self.assertRaises(ValueError):
                coordinates(*point)
        self.assertEqual(coordinates(0, 0), (0, 0))

    def test_geojson_order_and_sources_remain_separate(self):
        result = catalogues(metadata())
        self.assertEqual(len(result), 3)
        for _, _, stations in result:
            self.assertEqual(stations[0]["latitude"], 64)
            self.assertEqual(stations[0]["longitude"], -22)
        self.assertIsNone(result[2][2][0]["elevation_m"])

    def test_metadata_is_not_a_temperature_capability_guarantee(self):
        fields = [
            {
                "product": "official_10min",
                "station": "1",
                "field": "t",
                "numeric": {"n": 0},
            }
        ]
        rows = location_rows(
            metadata(), fields, [{"name": "Example", "latitude": 64, "longitude": -22}]
        )
        self.assertEqual(rows[0]["series_temperature_evidence"], "no_numeric_seen")
        self.assertEqual(rows[1]["series_temperature_evidence"], "not_established")
        self.assertEqual(rows[2]["series_temperature_evidence"], "not_established")

    def test_nearest_order_does_not_skip_missing_values(self):
        m = metadata()
        farther = {
            "station": 2,
            "type": "sj",
            "name": "B",
            "lat": 65,
            "lon": -22,
            "ele": 200,
        }
        m["metadata_/stations?active=true"][0]["payload"].insert(0, farther)
        fields = [
            {
                "product": "official_10min",
                "station": "2",
                "field": "t",
                "numeric": {"n": 10},
            }
        ]
        rows = location_rows(
            m, fields, [{"name": "Example", "latitude": 64, "longitude": -22}]
        )
        self.assertEqual([r["station_id"] for r in rows[:2]], ["1", "2"])
        self.assertEqual(rows[1]["series_temperature_evidence"], "numeric_seen")

    def test_same_id_twice_within_one_source_is_rejected(self):
        m = metadata()
        stations = m["metadata_/stations?active=true"][0]["payload"]
        stations.append(copy.deepcopy(stations[0]))
        with self.assertRaisesRegex(ValueError, "Duplicate ID"):
            catalogues(m)

    def test_sensitivity_denominator_includes_failed_attempts(self):
        audit = {
            "cutoff_utc": "2026-11-12T00:00:00Z",
            "temperature_profiles": [
                {
                    "product": "official_10min",
                    "station": "1",
                    "request_attempts": 10,
                    "successful_response_opportunities": 9,
                    "omitted_rows": 1,
                    "numeric_temperature": 8,
                    "numeric_polls_within_age_minutes": {"30": 5},
                }
            ],
        }
        self.assertEqual(sensitivity_rows(audit)[0]["fraction_of_attempts"], 0.5)
        for invalid in (9, -1, True, 1.5):
            audit["temperature_profiles"][0]["numeric_polls_within_age_minutes"][
                "30"
            ] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                sensitivity_rows(audit)

    def test_cli_rejects_different_snapshot_before_writing_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audit = root / "audit.json"
            audit.write_text(
                json.dumps({"last_request": 2, "cutoff_utc": "2026-11-12"})
            )
            (root / "manifest.json").write_text(
                json.dumps({"max_request_id": 1, "cutoff_utc": "2026-11-12"})
            )
            output = root / "results"
            with (
                patch(
                    "sys.argv",
                    [
                        "source_study",
                        "--profiles",
                        str(root),
                        "--audit",
                        str(audit),
                        "--locations",
                        str(root / "locations.json"),
                        "--output",
                        str(output),
                    ],
                ),
                self.assertRaisesRegex(ValueError, "same snapshot"),
            ):
                main()
            self.assertFalse(output.exists())
