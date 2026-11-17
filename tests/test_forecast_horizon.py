"""Complete final-day captures, not synthetic reconstructed model transitions."""

import hashlib
import json
import unittest
from datetime import datetime
from itertools import pairwise
from pathlib import Path

from tests.test_forecast import HA_AVAILABLE

if HA_AVAILABLE:
    from custom_components.vedur_is.forecast import ForecastCache, parse_forecast

EVIDENCE = json.loads(
    (Path(__file__).parent / "fixtures/forecast-horizon.json").read_text()
)
CAPTURES = EVIDENCE["responses"]


class HorizonEvidenceTests(unittest.TestCase):
    def test_complete_capture_integrity_and_receipt_order(self):
        self.assertEqual([r["request_id"] for r in CAPTURES], [240233, 240428])
        for capture in [*CAPTURES, EVIDENCE["shortened_horizon"]]:
            self.assertEqual(
                hashlib.sha256(capture["raw_body"].encode()).hexdigest(),
                capture["decoded_sha256"],
            )
            self.assertIn(f"stationId={capture['station_id']}", capture["url"])
            self.assertEqual(
                set(json.loads(capture["raw_body"])), {"today", "nextDays"}
            )
        self.assertLess(CAPTURES[0]["received_utc"], CAPTURES[1]["received_utc"])


@unittest.skipUnless(HA_AVAILABLE, "Run inside the pinned HA container")
class HorizonParserTests(unittest.TestCase):
    def test_past_rows_do_not_extend_captured_shorter_hourly_horizon(self):
        capture = EVIDENCE["shortened_horizon"]
        cache = ForecastCache(6975)
        now = datetime.fromisoformat(capture["received_utc"])
        data = json.loads(capture["raw_body"])
        cache.update(data, request_id=0, now=now, monotonic=0)
        view = cache.view(now, 0)
        self.assertEqual(len(view.hourly_points), 46)
        self.assertTrue(all(p.time > now for p in view.points))
        self.assertEqual(
            view.hourly_points[0].time.isoformat(), "2026-11-06T03:00:00+00:00"
        )
        self.assertEqual(
            view.hourly_points[-1].time.isoformat(), "2026-11-08T00:00:00+00:00"
        )

    def test_complete_response_keeps_real_spacing_and_no_ecm_humidity_filling(self):
        for capture, count in zip(CAPTURES, (97, 99), strict=True):
            batch = parse_forecast(json.loads(capture["raw_body"]), 1474)
            self.assertEqual(len(batch.points), count)
            self.assertEqual(batch.identical_duplicates, 21)
            steps = {
                (b.time - a.time).total_seconds() for a, b in pairwise(batch.points)
            }
            self.assertEqual(steps, {3600, 10800, 21600})
            for point in batch.points:
                if point.model == "ecm-is":
                    self.assertIsNone(point.humidity.value)
                    self.assertEqual(point.humidity.status, "null")
                    self.assertIsNotNone(point.temperature.value)
                    self.assertIsNone(point.precipitation.value)
                    self.assertEqual(
                        point.precipitation.status, "unverified_model_period"
                    )

    def test_model_boundary_moves_without_implying_a_model_issue_timestamp(self):
        cache = ForecastCache(1474)
        for capture, temperature, hourly_count, boundary in zip(
            CAPTURES,
            (-6, -5),
            (67, 70),
            ("2026-11-17T21:00:00+00:00", "2026-11-18T00:00:00+00:00"),
            strict=True,
        ):
            now = datetime.fromisoformat(capture["received_utc"])
            cache.update(
                json.loads(capture["raw_body"]),
                request_id=capture["request_id"],
                now=now,
                monotonic=now.timestamp(),
            )
            view = cache.view(now, now.timestamp())
            self.assertEqual(view.status, "available")
            self.assertEqual(len(view.hourly_points), hourly_count)
            self.assertEqual(view.hourly_points[-1].time.isoformat(), boundary)
            self.assertEqual(view.points[0].temperature.value, temperature)
            self.assertIsNone(view.model_issue_time)
            self.assertEqual(view.content_changed_at, now)
            self.assertTrue(all(p.model == "ig" for p in view.hourly_points))

    def test_rain_numbers_have_preceding_hour_not_whole_horizon_totals(self):
        for capture in CAPTURES:
            data = json.loads(capture["raw_body"])
            raw = {r["time"]: r for k in ("today", "nextDays") for r in data[k]}
            points = parse_forecast(data, 1474).points
            self.assertIsNone(points[0].precipitation.value)
            self.assertEqual(points[0].precipitation.status, "no_previous_point")
            for previous, point in pairwise(points):
                rain = point.precipitation
                if point.model == previous.model == "ig":
                    self.assertEqual(rain.value, raw[point.raw_time]["precipitation"])
                    self.assertEqual(rain.start, previous.time)
                    self.assertEqual(rain.end, point.time)
                    self.assertEqual((rain.end - rain.start).total_seconds(), 3600)
                else:
                    self.assertIsNone(rain.value)
                    self.assertIsNone(rain.start)
                    self.assertEqual(rain.raw, raw[point.raw_time]["precipitation"])
