"""Challenge the expanded receipt-time replay, not just its output counts."""

import json
import unittest
from datetime import UTC, datetime
from pathlib import Path

try:
    from custom_components.vedur_is.temperature import parse_observations
    from research.observation_coverage import FieldReplay
except ModuleNotFoundError as err:
    if err.name not in {"homeassistant", "aiohttp"}:
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(HA_AVAILABLE, "Run inside pinned HA")
class CoverageReplayTests(unittest.TestCase):
    def test_late_same_time_field_is_not_a_new_measurement(self):
        replay = FieldReplay()
        base = datetime(2026, 11, 1, tzinfo=UTC).timestamp()
        row = {"station": 1474, "time": "2026-11-01T00:00:00", "t": None}
        for request_id, delay, value in ((1, 300, None), (2, 600, 4), (3, 1500, 5)):
            reading = parse_observations([dict(row, t=value)], 1474)["temperature"]
            event = replay.step(
                reading, None, {"id": request_id, "finished": base + delay}
            )
        self.assertEqual(event, ("value_revision", 2))
        result = replay.summary()
        self.assertEqual(result["distinct_accepted_times"], 1)
        self.assertEqual(result["first_value_receipt_lag_minutes"]["median"], 10)
        self.assertEqual(
            result["display_status_poll_counts"],
            {"missing": 1, "current": 1, "retained": 1},
        )
        self.assertEqual(replay.state.sample.value, 5)
        self.assertEqual(replay.state.sample.expires_at, base + 1800)

    def test_failures_and_omissions_do_not_refresh_old_values(self):
        replay = FieldReplay()
        base = datetime(2026, 11, 1, tzinfo=UTC).timestamp()
        row = {"station": 1474, "time": "2026-11-01T00:00:00", "t": 0}
        replay.step(
            parse_observations([row], 1474)["temperature"],
            None,
            {"id": 1, "finished": base + 300},
        )
        replay.step(None, "http_503", {"id": 2, "finished": base + 600})
        self.assertEqual(replay.state.status(base + 600, base + 600), "retained")
        replay.step(
            parse_observations([], 1474)["temperature"],
            None,
            {"id": 3, "finished": base + 1800},
        )
        self.assertEqual(replay.state.status(base + 1800, base + 1800), "stale")
        self.assertEqual(replay.state.sample.value, 0)
        self.assertEqual(replay.state.sample.time.timestamp(), base)

    def test_future_and_rollback_do_not_change_accepted_cadence(self):
        replay = FieldReplay()
        base = datetime(2026, 11, 1, tzinfo=UTC).timestamp()
        for request_id, minute, receipt in ((1, 10, 15), (2, 40, 20), (3, 0, 25)):
            row = {"station": 1474, "time": f"2026-11-01T00:{minute:02d}:00", "t": 4}
            replay.step(
                parse_observations([row], 1474)["temperature"],
                None,
                {"id": request_id, "finished": base + receipt * 60},
            )
        result = replay.summary()
        self.assertEqual(result["distinct_accepted_times"], 1)
        self.assertEqual(result["parser_and_time_results"]["future_time"], 1)
        self.assertEqual(result["parser_and_time_results"]["out_of_order"], 1)
        self.assertEqual(replay.state.sample.time.timestamp(), base + 600)

    def test_withdrawal_is_not_silently_replaced_by_previous_numeric_value(self):
        replay = FieldReplay()
        base = datetime(2026, 11, 1, tzinfo=UTC).timestamp()
        for request_id, value in ((1, 3), (2, None), (3, 4)):
            row = {"station": 1474, "time": "2026-11-01T00:00:00", "t": value}
            replay.step(
                parse_observations([row], 1474)["temperature"],
                None,
                {"id": request_id, "finished": base + request_id * 300},
            )
            if value is None:
                self.assertIsNone(replay.state.sample)
        self.assertEqual(
            replay.summary()["same_time_transitions"],
            {"value_to_null": 1, "null_to_value": 1},
        )
        self.assertEqual(replay.state.sample.expires_at, base + 1800)

    def test_original_captured_revisions_replay_at_original_receipt_times(self):
        cases = json.loads(
            (ROOT / "tests/fixtures/observation-coverage.json").read_text()
        )
        transitions = 0
        for key, pair in cases.items():
            if len(pair) != 2:
                continue
            field, reason = key.split(":", 1)
            replay = FieldReplay()
            for case in pair:
                row = case["row"]
                self.assertIn(f"station_id={row['station']}", case["url"])
                self.assertEqual(len(case["body_sha256"]), 64)
                event = replay.step(
                    parse_observations([row], row["station"])[field],
                    None,
                    {
                        "id": case["request_id"],
                        "finished": datetime.fromisoformat(
                            case["received_utc"]
                        ).timestamp(),
                    },
                )
            self.assertEqual(event, (reason, pair[0]["request_id"]))
            self.assertEqual(pair[0]["row"]["time"], pair[1]["row"]["time"])
            transitions += 1
        self.assertGreater(transitions, 0)

    def test_report_accounts_for_every_field_and_missing_station(self):
        report = json.loads((ROOT / "research/observation-coverage.json").read_text())
        self.assertEqual(report["polls"], 4032)
        self.assertEqual(len(report["stations"]), 36)
        for station in report["stations"]:
            self.assertEqual(len(station["fields"]), 8)
            for field in station["fields"].values():
                self.assertEqual(
                    sum(field["display_status_poll_counts"].values()), report["polls"]
                )
                if field["distinct_accepted_times"] == 0:
                    self.assertNotIn("current", field["display_status_poll_counts"])
                    self.assertNotIn("retained", field["display_status_poll_counts"])
