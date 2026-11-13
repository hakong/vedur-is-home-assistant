"""Captured evidence and synthetic checks, not acceptance tests for new sensors."""

import csv
import json
import unittest
from datetime import datetime
from pathlib import Path

from research.moisture_study import FieldStudy, field_result, quality_flags

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = json.loads((ROOT / "tests/fixtures/moisture-evidence.json").read_text())


def request(example):
    return {
        "id": example["request_id"],
        "url": example["url"],
        "finished": datetime.fromisoformat(example["received_utc"]).timestamp(),
        "blob_sha256": example["body_sha256"],
    }


class CapturedMoistureTests(unittest.TestCase):
    def test_provider_definitions_are_one_minute_not_ten_minute_averages(self):
        fields = EVIDENCE["parameter_definitions"]["fields"]
        self.assertEqual(fields["rh"], "Humidity (1-min average), %")
        self.assertEqual(fields["td"], "Dew point (1-min average), °C")

    def test_late_fields_are_not_deduplicated_by_timestamp(self):
        for key, expected in (("rh", 72), ("td", 5.28)):
            before, after = EVIDENCE["examples"][f"{key}:null_to_numeric"]
            self.assertEqual(before["row"]["time"], after["row"]["time"])
            self.assertIsNone(before["row"][key])
            self.assertEqual(after["row"][key], expected)
            item = FieldStudy(key)
            item.add(before["row"], request(before))
            transition = item.add(after["row"], request(after))
            self.assertEqual(transition[0], "null_to_numeric")
            self.assertEqual(item.counts, {"null": 1, "numeric": 1})

    def test_humidity_above_100_is_preserved_as_evidence_not_clamped(self):
        case = EVIDENCE["examples"]["kauptun_quality_flag"][0]
        row = case["row"]
        self.assertEqual(row["station"], 31475)
        self.assertEqual(row["rh"], 101)
        self.assertIsNone(row["td"])
        self.assertEqual(quality_flags(row), ["humidity_outside_nominal_range"])
        self.assertEqual(row["rh"], 101)

    def test_inventory_accounts_for_every_poll_and_every_requested_station(self):
        with (ROOT / "research/moisture-inventory.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), len(EVIDENCE["station_ids"]) * 3)
        self.assertEqual(
            {int(row["station"]) for row in rows}, set(EVIDENCE["station_ids"])
        )
        for row in rows:
            self.assertEqual(int(row["attempts"]), EVIDENCE["polls"])
            self.assertEqual(
                sum(
                    int(row[key])
                    for key in (
                        "numeric",
                        "null",
                        "absent",
                        "invalid",
                        "invalid_time",
                        "omitted",
                        "duplicate_station",
                        "failed_response",
                    )
                ),
                EVIDENCE["polls"],
            )
        pilot = {row["field"]: row for row in rows if row["station"] == "1474"}
        for key in ("rh", "td"):
            self.assertEqual(pilot[key]["numeric"], "3021")
            self.assertEqual(pilot[key]["age_ge_30min_polls"], "22")


class SyntheticMoistureTests(unittest.TestCase):
    def test_types_and_missingness_are_separate_from_range_checks(self):
        for value in (True, "50", "", float("nan"), float("inf"), 10**1000):
            self.assertEqual(field_result({"rh": value}, "rh"), "invalid")
        self.assertEqual(field_result({}, "rh"), "absent")
        self.assertEqual(field_result({"rh": None}, "rh"), "null")
        for value in (0, 100, 101):
            self.assertEqual(field_result({"rh": value}, "rh"), "numeric")

    def test_partial_fields_do_not_infer_dew_point(self):
        row = {"t": 10, "rh": 100, "td": None}
        self.assertEqual(quality_flags(row), [])
        self.assertIsNone(row["td"])
        self.assertEqual(
            quality_flags({"t": 10, "td": 11}), ["dew_point_above_temperature"]
        )

    def test_same_time_numeric_revision_and_withdrawal_are_counted(self):
        case = EVIDENCE["examples"]["pilot_row"][0]
        item = FieldStudy("rh")
        for value in (50, 50, 51, None, 52):
            item.add(dict(case["row"], rh=value), request(case))
        self.assertEqual(
            item.transitions,
            {
                "numeric_revision": 1,
                "numeric_to_null": 1,
                "null_to_numeric": 1,
            },
        )
        self.assertEqual(len(item.numeric_times), 1)

    def test_future_and_old_ages_are_not_hidden_by_receipt_time(self):
        case = EVIDENCE["examples"]["pilot_row"][0]
        item = FieldStudy("rh")
        receipt = request(case)
        for stamp in ("2026-11-02T22:50:00", "2026-11-01T20:50:00"):
            item.add(dict(case["row"], time=stamp), receipt)
        result = item.summary(1474)
        self.assertEqual(result["future_polls"], 1)
        self.assertEqual(result["age_ge_30min_polls"], 1)
        self.assertLess(result["age_min_minutes"], 0)

    def test_date_only_is_not_an_observation_time(self):
        case = EVIDENCE["examples"]["pilot_row"][0]
        item = FieldStudy("rh")
        item.add(dict(case["row"], time="2026-11-01"), request(case))
        self.assertEqual(item.counts, {"invalid_time": 1})


if __name__ == "__main__":
    unittest.main()
