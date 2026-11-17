"""Final archived rain evidence and labelled synthetic audit faults, not HA rain support."""

import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from research.audit import utc_time
from research.observed_precipitation_study import amount, study, value_kind, window

ROOT = Path(__file__).resolve().parents[1]
REPORT = json.loads((ROOT / "research/observed-precipitation-final.json").read_text())
CASES = json.loads(
    (ROOT / "tests/fixtures/observed-precipitation-final.json").read_text()
)


class FinalObservedRainTests(unittest.TestCase):
    def test_all_requests_accounted_and_missing_counter_not_explicit_null(self):
        counts = REPORT["counts"]
        self.assertEqual(counts["polls"], 53384)
        self.assertEqual(
            sum(
                counts[k]
                for k in (
                    "official_response_polls",
                    "detail_response_polls",
                    "latest_response_polls",
                    "provider_error_in_http_200",
                    "transport_or_capture_failure",
                )
            ),
            counts["polls"],
        )
        self.assertEqual(REPORT["value_kinds"]["official_10min:r:null"], 114870)
        self.assertEqual(REPORT["value_kinds"]["official_hour:r:null"], 114867)
        self.assertEqual(REPORT["value_kinds"]["official_hour:r_raw:missing"], 114867)
        self.assertNotIn("official_hour:r_raw:null", REPORT["value_kinds"])

    def test_matching_polls_are_not_unique_wet_periods_or_hindsight(self):
        rows = REPORT["stations"].values()
        self.assertEqual(sum(r.get("match_at_receipt", 0) for r in rows), 335)
        self.assertEqual(
            sum(r["unique_periods"].get("matching_end_times", 0) for r in rows), 198
        )
        self.assertEqual(
            sum(r["unique_periods"].get("wet_matching_end_times", 0) for r in rows), 80
        )
        self.assertEqual(sum(r.get("only_complete_later", 0) for r in rows), 681)
        self.assertEqual(
            sum(r.get("retrospective_matching_polls", 0) for r in rows), 1016
        )
        self.assertTrue(
            all(r["matching_row_age_minutes"].get("max", 0) < 30 for r in rows)
        )

    def test_real_same_timestamp_null_to_amount_must_not_be_timestamp_deduplicated(
        self,
    ):
        case = CASES["latest_same_time_revision"]
        self.assertEqual(case["before_source"]["request_id"], 211)
        self.assertEqual(case["after_source"]["request_id"], 300)
        self.assertEqual(
            case["before"]["observationTime"], case["after"]["observationTime"]
        )
        self.assertIsNone(amount(case["before"]))
        self.assertEqual(amount(case["after"]), 0.1)
        self.assertLess(
            utc_time(case["before_source"]["received_utc"]),
            utc_time(case["after_source"]["received_utc"]),
        )

    def test_counter_decreases_do_not_establish_rain_or_the_cause(self):
        case = CASES["largest_counter_decrease"]
        self.assertEqual(case["station"], 4380)
        self.assertEqual(case["before_source"]["request_id"], 245328)
        self.assertEqual(case["after_source"]["request_id"], 245376)
        self.assertEqual(case["before"]["r_raw"], 54692.52)
        self.assertEqual(case["after"]["r_raw"], 625.53)
        self.assertLess(
            utc_time(case["before"]["time"]), utc_time(case["after"]["time"])
        )
        self.assertIsNone(amount(case["before"], "r"))
        self.assertIsNone(amount(case["after"], "r"))
        self.assertAlmostEqual(CASES["counter_decrease"]["raw_counter_decrease"], 0.01)

    def test_numeric_rain_can_still_have_an_old_measurement_end(self):
        case = CASES["old_numeric_latest_1474"]
        age = (
            utc_time(case["latest_source"]["received_utc"])
            - utc_time(case["latest"]["observationTime"])
        ).total_seconds() / 60
        self.assertIsNotNone(amount(case["latest"]))
        self.assertAlmostEqual(age, case["row_age_minutes"])
        self.assertGreater(age, 178)

    def test_later_receipt_can_return_an_earlier_observation(self):
        case = CASES["latest_time_regression"]
        self.assertEqual(case["station"], 1474)
        self.assertGreater(
            utc_time(case["after_source"]["received_utc"]),
            utc_time(case["before_source"]["received_utc"]),
        )
        self.assertLess(
            utc_time(case["after"]["observationTime"]),
            utc_time(case["before"]["observationTime"]),
        )

    def test_complete_captured_wet_window_preserves_all_six_sources(self):
        case = CASES["match_at_receipt:wet"]
        received = utc_time(case["latest_source"]["received_utc"])
        details = {}
        for item in case["details_at_receipt"]:
            self.assertEqual(item["row"]["station"], case["station"])
            self.assertLessEqual(utc_time(item["source"]["received_utc"]), received)
            self.assertEqual(len(item["source"]["body_sha256"]), 64)
            details[utc_time(item["row"]["observationTime"]).timestamp()] = (
                item["row"],
                item["source"],
            )
        total, rows = window(
            details, utc_time(case["latest"]["observationTime"]).timestamp()
        )
        self.assertGreater(total, 0)
        self.assertAlmostEqual(total, amount(case["latest"]))
        self.assertEqual(len(rows), 6)

    def test_value_kinds_preserve_missing_null_invalid_and_zero(self):
        self.assertEqual(value_kind({}), "missing")
        for value, expected in (
            (None, "null"),
            (False, "invalid"),
            ("0", "invalid"),
            (-1, "invalid"),
            (float("nan"), "invalid"),
            (float("inf"), "invalid"),
            (0, "zero"),
            (0.1, "positive"),
        ):
            self.assertEqual(value_kind({"precipitation": value}), expected)


class SyntheticRainAuditTests(unittest.TestCase):
    def setUp(self):
        self.end = datetime(2026, 11, 12, 12, tzinfo=UTC)
        self.details = [
            {
                "station": 1474,
                "observationTime": (self.end - timedelta(minutes=10 * i)).isoformat(),
                "precipitation": 0.1,
            }
            for i in range(6)
        ]
        self.latest = {
            "station": 1474,
            "observationTime": self.end.isoformat(),
            "precipitation": 0.6,
        }

    def run_study(self, events, *, corrupt=False):
        requests, bodies = [], {}
        for number, (kind, body) in enumerate(events, 1):
            job = (
                "gott_details_previous_1474" if kind == "detail" else "gott_latest_1474"
            )
            requests.append(
                {
                    "id": number,
                    "job_id": job,
                    "status": 200,
                    "error": None,
                    "truncated": False,
                    "blob_sha256": "0" * 64,
                    "url": "https://www.gottvedur.is/api/observations/detailsByHour/?stationId=1474&hour=2026-11-12T12:00:00"
                    if kind == "detail"
                    else "https://www.gottvedur.is/api/observations/latest/?stationId=1474",
                    "finished": self.end.timestamp() + number * 60,
                }
            )
            bodies[number] = json.dumps(body).encode()
        db, cutoff = MagicMock(), MagicMock()
        cutoff.fetchone.return_value = (requests[-1]["finished"],)
        db.execute.side_effect = [requests, cutoff]
        with (
            patch(
                "research.observed_precipitation_study.sqlite3.connect", return_value=db
            ),
            patch(
                "research.observed_precipitation_study.read_response",
                side_effect=ValueError("checksum mismatch")
                if corrupt
                else lambda r, _: bodies[r["id"]],
            ),
        ):
            return study(Path("synthetic.sqlite3"), Path("synthetic_archive"))

    def test_late_sixth_sample_is_not_known_to_the_earlier_poll(self):
        report, _ = self.run_study(
            [
                ("detail", self.details[:-1]),
                ("latest", self.latest),
                ("detail", self.details),
            ]
        )
        station = report["stations"]["1474"]
        self.assertEqual(station["incomplete_at_receipt"], 1)
        self.assertEqual(station["only_complete_later"], 1)
        self.assertNotIn("match_at_receipt", station)

    def test_replacement_hour_withdraws_omitted_rows(self):
        for replacement in ([], self.details[:-1]):
            report, _ = self.run_study(
                [
                    ("detail", self.details),
                    ("detail", replacement),
                    ("latest", self.latest),
                ]
            )
            self.assertEqual(
                report["counts"]["detail_replies_omitting_previously_seen_times"], 1
            )
            station = report["stations"]["1474"]
            self.assertEqual(station["incomplete_at_receipt"], 1)
            self.assertNotIn("retrospective_complete_polls", station)

    def test_repeated_matching_polls_do_not_create_more_unique_periods(self):
        report, _ = self.run_study(
            [("detail", self.details), ("latest", self.latest), ("latest", self.latest)]
        )
        station = report["stations"]["1474"]
        self.assertEqual(station["match_at_receipt"], 2)
        self.assertEqual(station["unique_periods"]["wet_matching_end_times"], 1)

    def test_null_revision_withdraws_one_detail_not_zero_fills_it(self):
        revised = [
            {**row, "precipitation": None} if i == 0 else row
            for i, row in enumerate(self.details)
        ]
        report, _ = self.run_study(
            [("detail", self.details), ("detail", revised), ("latest", self.latest)]
        )
        self.assertEqual(report["stations"]["1474"]["same_time_amount_revisions"], 1)
        self.assertEqual(report["stations"]["1474"]["incomplete_at_receipt"], 1)

    def test_corrupt_archive_is_an_audit_failure_not_an_upstream_outage(self):
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            self.run_study([("latest", self.latest)], corrupt=True)
