"""Keep independent polling and legacy substitutions out of mismatch counts."""

import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from research.parallel_ha import classify_entity
from research.parallel_history import (
    check,
    evidence_status,
    normalize,
    outside_age_limit,
)


class ParallelHistoryTests(unittest.TestCase):
    def test_slow_station_expiry_is_bounded(self):
        end = datetime(2026, 12, 16, 4, tzinfo=UTC)
        observed = end + timedelta(minutes=45)
        attrs = {"expires_at": (end + timedelta(minutes=70)).isoformat()}
        self.assertFalse(outside_age_limit("observation", end, observed, attrs))
        self.assertTrue(outside_age_limit("observation", end, observed, {}))
        attrs["expires_at"] = (end + timedelta(hours=2)).isoformat()
        capped = end + timedelta(minutes=70)
        self.assertTrue(outside_age_limit("observation", end, capped, attrs))

    def test_match_distinguishes_a_later_collector_poll(self):
        self.assertEqual(evidence_status(5, 10, [(8, 5)]), "matched_by_recording")
        self.assertEqual(
            evidence_status(5, 10, [(8, 6), (12, 5)]), "matched_later_poll"
        )
        self.assertEqual(evidence_status(5, 10, [(8, 6)]), "different_saved_values")
        self.assertEqual(evidence_status(5, 10, []), "not_sampled")

    def test_units_preserve_observation_and_amount_meaning(self):
        self.assertAlmostEqual(normalize("36", "f", "km/h"), 10)
        self.assertEqual(normalize("32", "t", "°F"), 0)
        self.assertEqual(normalize("0", "precipitation", "mm"), 0)
        self.assertIsNone(normalize("1", "precipitation", "mm/h"))

    def test_inventory_excludes_dynamic_and_unsupported_entities(self):
        item = {
            "platform": "vedur_is",
            "entity_id": "sensor.any",
            "unique_id": "vedur_is_1474_f",
            "disabled_by": None,
        }
        self.assertEqual(classify_entity(item)["field"], "f")
        self.assertIsNone(
            classify_entity(dict(item, unique_id="vedur_is_home_weather_f"))
        )
        self.assertIsNone(classify_entity(dict(item, unique_id="vedur_is_1474_r")))
        self.assertIsNone(classify_entity(dict(item, disabled_by="user")))
        self.assertIsNone(classify_entity(dict(item, entity_id="person.test")))

    def test_official_rain_cannot_match_website_evidence(self):
        end = datetime(2026, 12, 16, 4, tzinfo=UTC)
        trial = {
            "started_utc": end.isoformat(),
            "ends_utc": "2026-12-16T05:00:00+00:00",
            "entities": [
                {
                    "entity_id": "sensor.rain",
                    "station_id": 6459,
                    "kind": "rain",
                    "field": "precipitation",
                }
            ],
        }
        row = {
            "entity_id": "sensor.rain",
            "state": "0",
            "last_updated": "2026-12-16T04:21:00+00:00",
            "attributes": {
                "station_id": 6459,
                "unit_of_measurement": "mm",
                "source_product": "official_aws_hourly",
                "source_field": "r",
                "count_measurements": 6,
                "period_end": end.isoformat(),
                "period_start": "2026-12-16T03:00:00+00:00",
            },
        }
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            (data / "history.json").write_text(json.dumps([[row]]))
            versions = {(6459, end, "precipitation"): [(end.timestamp(), 175.8)]}
            with patch(
                "research.parallel_history.load_evidence", return_value=(versions, {})
            ):
                stop = datetime.fromisoformat(trial["ends_utc"])
                self.assertEqual(
                    check(trial, data, data, stop)["by_kind"]["rain"]["not_sampled"], 1
                )
                versions[6459, end, "r"] = [(end.timestamp(), 0)]
                counts = check(trial, data, data, stop)["by_kind"]["rain"]
                self.assertEqual(counts["matched_by_recording"], 1)
                self.assertNotIn("wrong_provenance", counts)

    def test_audit_flags_bad_provenance_and_excludes_legacy_station_fallback(self):
        begin, end = "2026-11-27T09:00:00+00:00", "2026-11-27T11:00:00+00:00"
        measurement_time = datetime(2026, 11, 27, 9, tzinfo=UTC)
        version = (measurement_time.timestamp(), 4.0)
        observation = {
            "entity_id": "sensor.new_wind",
            "station_id": 1474,
            "field": "f",
            "kind": "observation",
        }
        legacy = dict(observation, entity_id="sensor.old_wind", kind="legacy")
        trial = {
            "started_utc": begin,
            "ends_utc": end,
            "entities": [observation, legacy],
        }
        values = {
            "state": "4",
            "last_updated": "2026-11-27T09:45:00+00:00",
            "attributes": {
                "observation_time": begin,
                "unit_of_measurement": "m/s",
                "station_id": 1474,
                "observation_station_id": 31475,
                "source_field": "f",
                "source_product": "wrong",
            },
        }
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            (data / "history.json").write_text(
                json.dumps(
                    [
                        [dict(values, entity_id=entry["entity_id"])]
                        for entry in trial["entities"]
                    ]
                )
            )
            with patch(
                "research.parallel_history.load_evidence",
                return_value=(
                    {(1474, measurement_time, "f"): [version]},
                    {},
                ),
            ):
                result = check(trial, data, data, datetime.fromisoformat(end))
        self.assertEqual(result["by_kind"]["observation"]["wrong_provenance"], 1)
        self.assertEqual(result["by_kind"]["observation"]["outside_age_limit"], 1)
        self.assertEqual(result["by_kind"]["legacy"]["substituted_station"], 1)
        self.assertEqual(result["legacy_comparison"], {})
