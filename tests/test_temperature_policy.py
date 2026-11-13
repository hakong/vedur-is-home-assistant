"""Acceptance examples for the design sketch, not proof of HA runtime behaviour."""

import tempfile
import unittest
from pathlib import Path

from research.audit import utc_time
from research.collector import Archive
from research.plan import make_config
from research.replay_temperature_policy import STATIONS, deliver, replay
from research.temperature_policy import MISSING, TemperaturePolicy
from tests.test_audit import CASES, raw


class TemperaturePolicyTests(unittest.TestCase):
    def test_archive_replay_counts_failure_and_repeated_old_success(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = make_config(
                [{"station_id": sid, "type": "sj"} for sid in STATIONS]
            )
            config["jobs"] = [j for j in config["jobs"] if j["id"] == "official_10min"]
            archive = Archive(root, config)
            job = config["jobs"][0]
            for minute, status in ((3, 200), (8, 503), (33, 200)):
                at = utc_time("2026-11-02T00:00:00").timestamp() + minute * 60
                rid = archive.db.execute(
                    "INSERT INTO requests(job_id,scheduled_at,started,url) VALUES (?,?,?,?)",
                    (job["id"], at, at, job["url"]),
                ).lastrowid
                archive.record(
                    rid,
                    job,
                    {
                        "body": b'[{"station":1474,"time":"2026-11-02T00:00:00","t":0}]',
                        "status": status,
                        "error": None,
                        "started": at,
                        "finished": at + 1,
                        "elapsed": 1,
                        "headers": {},
                        "url": job["url"],
                        "final_url": job["url"],
                        "truncated": False,
                    },
                )
            archive.close()
            result = replay(root / "index.sqlite3", root)
            station = next(s for s in result["stations"] if s["station_id"] == 1474)
            self.assertEqual(
                station["states"], {"current": 1, "retained": 1, "stale": 1}
            )
            self.assertEqual(station["retained_reasons"], {"http_503": 1})
            self.assertEqual(station["attempts"], 3)

    def test_replay_rejects_duplicate_rows_and_non_list_payloads(self):
        row = {"station": 1474, "time": "2026-11-01T00:00:00", "t": 5}
        now = utc_time("2026-11-01T00:03:00").timestamp()
        for payload, reason in (
            ([row, row], "duplicate_station"),
            ({"status": 500}, "invalid_response"),
        ):
            result = deliver(TemperaturePolicy(), payload, 1474, now)
            self.assertFalse(result.available)
            self.assertEqual(result.latest_result, reason)

    def test_omitted_station_retains_only_previously_accepted_measurement(self):
        policy = TemperaturePolicy()
        self.assertEqual(deliver(policy, [], 1474, 0).status, "missing")
        policy.receive(180, 0, 5)
        self.assertEqual(deliver(policy, [], 1474, 480).status, "retained")
        self.assertFalse(deliver(policy, [], 1474, 1800).available)

    def test_healthy_zero_negative_and_precision_are_preserved(self):
        for value in (0, -1.25, 8.451):
            p = TemperaturePolicy().receive(60, 0, value)
            self.assertEqual((p.status, p.available, p.value), ("current", True, value))
            self.assertEqual(p.observation_time, 0)

    def test_failed_fetch_retains_original_time_then_expires_without_fetch(self):
        policy = TemperaturePolicy()
        policy.receive(3 * 60, 0, 4.2)
        retained = policy.receive(8 * 60, problem="timeout")
        self.assertEqual((retained.status, retained.value), ("retained", 4.2))
        self.assertEqual(retained.expires_at, 30 * 60)
        self.assertTrue(policy.view(30 * 60 - 0.001).available)
        expired = policy.view(30 * 60)
        self.assertEqual(
            (expired.status, expired.available, expired.value), ("stale", False, None)
        )
        self.assertEqual(expired.observation_time, 0)

    def test_repeated_success_does_not_extend_lifetime(self):
        policy = TemperaturePolicy()
        for minute in (3, 8, 13, 18, 23, 28, 33):
            result = policy.receive(minute * 60, 0, 5)
            self.assertEqual(result.expires_at, 30 * 60)
        self.assertEqual(result.status, "stale")

    def test_soft_deadline_transitions_without_fetch(self):
        policy = TemperaturePolicy()
        policy.receive(180, 0, 5)
        self.assertEqual(policy.view(20 * 60 - 0.001).status, "current")
        self.assertEqual(policy.view(20 * 60).status, "retained")

    def test_missing_newer_field_retains_old_sample_not_new_row_time(self):
        for value in (None, MISSING):
            policy = TemperaturePolicy()
            policy.receive(180, 0, 5)
            held = policy.receive(780, 600, value)
            self.assertEqual(
                (held.status, held.value, held.observation_time), ("retained", 5, 0)
            )
            self.assertEqual(policy.view(1800).status, "stale")

    def test_null_revision_withdraws_same_time_sample(self):
        policy = TemperaturePolicy()
        policy.receive(180, 0, 5)
        revised = policy.receive(480, 0, None)
        self.assertEqual(
            (revised.status, revised.available, revised.value), ("missing", True, None)
        )
        restored = policy.receive(540, 0, 4.9)
        self.assertEqual((restored.value, restored.expires_at), (4.9, 1800))

    def test_same_time_numeric_revision_keeps_original_expiry(self):
        policy = TemperaturePolicy()
        policy.receive(180, 0, 5)
        revised = policy.receive(480, 0, 4.9)
        self.assertEqual((revised.value, revised.expires_at), (4.9, 1800))

    def test_older_response_cannot_roll_back_newer_record(self):
        policy = TemperaturePolicy()
        policy.receive(780, 600, 5)
        older = policy.receive(1080, 0, 7)
        self.assertEqual(
            (older.status, older.value, older.observation_time), ("retained", 5, 600)
        )
        self.assertEqual(older.latest_result, "out_of_order")

    def test_invalid_values_and_future_time_do_not_poison_cache(self):
        for value in (True, "5", float("nan"), float("inf"), -9999, 10**1000):
            policy = TemperaturePolicy()
            policy.receive(180, 0, 5)
            held = policy.receive(780, 600, value)
            self.assertEqual((held.value, held.latest_result), (5, "invalid_value"))
        policy = TemperaturePolicy()
        self.assertEqual(policy.receive(180, 9999999999, 7).status, "error")
        self.assertEqual(policy.receive(240, 0, 5).status, "current")

    def test_missing_and_fetch_failure_without_sample_are_distinct(self):
        self.assertEqual(TemperaturePolicy().view(0).status, "waiting")
        missing = TemperaturePolicy().receive(180, 0, None)
        self.assertTrue(missing.available)
        self.assertIsNone(missing.value)
        error = TemperaturePolicy().receive(180, problem="http_503")
        self.assertFalse(error.available)
        self.assertEqual(error.status, "error")

    def test_restart_does_not_restore_old_value(self):
        before = TemperaturePolicy()
        before.receive(180, 0, 5)
        after = TemperaturePolicy()
        self.assertIsNone(after.view(240).value)

    def test_clock_rollback_is_not_silent_rejuvenation(self):
        policy = TemperaturePolicy()
        policy.receive(180, 0, 5)
        policy.view(1800)
        with self.assertRaises(ValueError):
            policy.view(1200)

    def test_expired_response_stays_unavailable_until_recent_measurement(self):
        policy = TemperaturePolicy()
        self.assertEqual(policy.receive(3600, 0, 5).status, "stale")
        self.assertEqual(policy.receive(3660, 0, 5).status, "stale")
        self.assertEqual(policy.receive(3720, 3600, 6).status, "current")

    def test_captured_late_temperature_becomes_available_at_unchanged_timestamp(self):
        policy = TemperaturePolicy()
        for name, expected in (
            ("partial_ten_minute", "missing"),
            ("completed_ten_minute", "current"),
        ):
            row = raw(name)
            result = policy.receive(
                CASES[name]["finished"], utc_time(row["time"]).timestamp(), row["t"]
            )
            self.assertEqual(result.status, expected)
        self.assertEqual(result.value, 10.1)
