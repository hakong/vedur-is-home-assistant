"""Synthetic summaries plus a captured revision; not HA freshness-policy tests."""

import unittest

from research.temperature_inventory import counts, inventory
from tests.test_audit import replay


def profile(**overrides):
    return {
        "product": "official_10min",
        "station": "3470",
        "request_attempts": 2,
        "successful_response_opportunities": 2,
        "omitted_rows": 0,
        **replay(["partial_ten_minute", "completed_ten_minute"]),
        **overrides,
    }


def rows(profiles, stations=None):
    return inventory(
        {"temperature_profiles": profiles, "cutoff_utc": "2026-11-12T10:47:55Z"},
        stations or [{"station_id": 3470, "name": "Example", "owner": "IMO"}],
    )


class TemperatureInventoryTests(unittest.TestCase):
    def test_captured_late_field_is_not_counted_as_available_on_first_poll(self):
        row = rows([profile()])[0]
        self.assertEqual(row["numeric_temperature"], 1)
        self.assertEqual(row["no_numeric_temperature"], 1)
        self.assertEqual(row["late_temperature_revisions"], 1)
        self.assertEqual(row["numeric_poll_fraction"], 0.5)

    def test_missing_product_is_not_zero_coverage(self):
        row = rows([])[0]
        self.assertEqual(row["evidence"], "not_sampled")
        self.assertIsNone(row["numeric_poll_fraction"])
        self.assertIsNone(row["attempts"])

    def test_all_failures_are_distinct_from_all_omitted_rows(self):
        failed = {
            "product": "gott_latest",
            "station": "3470",
            "request_attempts": 2,
            "successful_response_opportunities": 0,
            "omitted_rows": 0,
        }
        omitted = {**failed, "successful_response_opportunities": 2, "omitted_rows": 2}
        self.assertEqual(rows([failed])[1]["no_usable_response"], 2)
        self.assertEqual(rows([omitted])[1]["station_omitted"], 2)
        self.assertEqual(rows([failed])[1]["evidence"], "sampled_no_numeric_value")
        self.assertEqual(rows([failed])[1]["numeric_poll_fraction"], 0)

    def test_every_attempt_has_exactly_one_outcome(self):
        p = profile(
            request_attempts=5,
            successful_response_opportunities=4,
            omitted_rows=1,
            invalid_provider_record_or_time=1,
        )
        self.assertEqual(sum(v for k, v in counts(p).items() if k != "attempts"), 5)
        self.assertEqual(counts(p)["no_usable_response"], 1)

    def test_inconsistent_negative_or_boolean_counts_are_rejected(self):
        for overrides in (
            {"request_attempts": 1},
            {"omitted_rows": -1},
            {"request_attempts": True},
            {"numeric_temperature": 7},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                counts(profile(**overrides))

    def test_repeated_old_values_are_not_described_as_fresh(self):
        p = profile(
            poll_temperature_age_minutes={
                "count": 1,
                "median": 1000,
                "p95": 1000,
                "max": 1000,
            }
        )
        row = rows([p])[0]
        self.assertEqual(row["evidence"], "numeric_seen")
        self.assertEqual(row["numeric_age_median_minutes"], 1000)
        self.assertNotIn("available", row)

    def test_future_values_remain_flagged_not_silently_corrected(self):
        row = rows([profile(future_temperature_timestamp=1)])[0]
        self.assertEqual(row["future_numeric_count"], 1)

    def test_same_name_does_not_merge_station_ids(self):
        stations = [{"station_id": sid, "name": "Reykjavik"} for sid in (1, 1470)]
        result = rows([], stations)
        self.assertEqual(len(result), 6)
        self.assertEqual({r["station_id"] for r in result}, {"1", "1470"})

    def test_duplicate_profiles_and_stations_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Duplicate station/product"):
            rows([profile(), profile()])
        with self.assertRaisesRegex(ValueError, "Duplicate station ID"):
            rows([], [{"station_id": 1, "name": "A"}] * 2)

    def test_mismatched_age_samples_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "sample count mismatch"):
            rows([profile(poll_temperature_age_minutes={"count": 0})])
