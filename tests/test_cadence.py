"""Replay clock and provider timing without speeding up HA's timers."""

import unittest
from datetime import UTC, datetime

from tests.test_temperature_runtime import HA_AVAILABLE

if HA_AVAILABLE:
    from custom_components.vedur_is.cadence import ObservationCadence
    from custom_components.vedur_is.temperature import MeasurementState, Reading


@unittest.skipUnless(HA_AVAILABLE, "Run in pinned HA container")
class CadenceTests(unittest.TestCase):
    def setUp(self):
        self.cadence, self.measurement = ObservationCadence(), MeasurementState()

    def check(self, minute, observed, *, result="value"):
        reading = Reading(datetime.fromtimestamp(observed * 60, UTC), 2.1, result)
        self.cadence.observe({"temperature": reading}, minute * 60, minute * 60)
        self.measurement.accept(
            reading,
            minute * 60,
            minute * 60,
            expire_seconds=self.cadence.expiry_seconds,
        )

    def test_regular_reports_learn_cadence_but_never_move_sample_time(self):
        for interval, expiry in ((10, 30), (30, 40), (60, 70)):
            with self.subTest(interval=interval):
                self.setUp()
                for poll in range(0, interval * 3 + 1, 5):
                    self.check(poll + 5, poll // interval * interval)
                self.assertEqual(self.cadence.interval, interval * 60)
                final_stamp = interval * 3
                self.assertEqual(
                    self.measurement.sample.expires_at, (final_stamp + expiry) * 60
                )
                self.check(final_stamp + expiry - 1, final_stamp)
                self.assertEqual(
                    self.measurement.sample.time.timestamp(), final_stamp * 60
                )
                self.assertEqual(
                    self.measurement.status(
                        (final_stamp + expiry - 1) * 60, (final_stamp + expiry - 1) * 60
                    ),
                    "retained",
                )
                self.assertEqual(
                    self.measurement.status(
                        (final_stamp + expiry) * 60, (final_stamp + expiry) * 60
                    ),
                    "stale",
                )

    def test_unobserved_and_irregular_gaps_do_not_extend_expiry(self):
        for minute in (0, 60, 120, 180):
            self.check(minute + 5, minute)
        self.assertIsNone(self.cadence.interval)
        for poll in range(185, 365, 5):
            self.check(poll + 5, (poll // 60 * 60) if poll < 300 else 300)
        self.assertEqual(self.cadence.interval, None)

    def test_future_and_missing_reports_do_not_learn(self):
        for minute in range(0, 200, 5):
            self.check(minute, minute // 60 * 60, result="null")
            self.check(minute, minute + 1)
        self.assertIsNone(self.cadence.interval)
