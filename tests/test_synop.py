"""SYNOP present-weather identity, time, and code regressions."""

import json
import unittest
from datetime import UTC, datetime
from pathlib import Path

from tests.test_forecast import HA_AVAILABLE

if HA_AVAILABLE:
    from custom_components.vedur_is.synop import CLOUDLESS, parse_present_weather
    from custom_components.vedur_is.temperature import InvalidResponse

CAPTURE = json.loads(
    (Path(__file__).parent / "fixtures/synop-condition.json").read_text()
)
SHOWERS = CAPTURE["showers"]["row"]
NEARBY = CAPTURE["nearby"]["row"]
CLEAR = CAPTURE["clear"]["row"]
CLEAR_DAY = CAPTURE["clear_day"]["row"]


@unittest.skipUnless(HA_AVAILABLE, "Run in pinned HA container")
class SynopParserTests(unittest.TestCase):
    def test_captured_report_uses_observation_time_not_created_time(self):
        reading = parse_present_weather([SHOWERS], 1)
        self.assertEqual(reading.time, datetime(2026, 11, 24, 6, tzinfo=UTC))
        self.assertEqual((reading.value, reading.result), (80, "value"))
        self.assertEqual(dict(reading.source_context)["weather_code"], 80)

    def test_captured_nearby_precipitation_is_not_station_weather(self):
        reading = parse_present_weather([NEARBY], 1)
        self.assertEqual(reading.result, "quality_rejected")
        self.assertIsNone(reading.value)
        self.assertEqual(reading.raw_value, 15)

    def test_captured_zero_total_cloud_cover_is_an_observed_clear_sky(self):
        reading = parse_present_weather([CLEAR], 178)
        self.assertEqual((reading.value, reading.result), (CLOUDLESS, "value"))
        self.assertEqual(
            dict(reading.source_context), {"source_field": "n", "cloud_cover_oktas": 0}
        )
        self.assertEqual(reading.time, datetime(2026, 11, 9, 6, tzinfo=UTC))

    def test_only_exact_observed_zero_qualifies_and_weather_code_takes_priority(self):
        for value in (None, False, 0.0, "0", 1, 8, 9):
            with self.subTest(cover=value):
                reading = parse_present_weather([dict(CLEAR, n=value)], 178)
                self.assertIsNone(reading.value)
        for code, expected in ((80, 80), (15, None), (0, None), (100, None)):
            with self.subTest(code=code):
                reading = parse_present_weather([dict(CLEAR, w=code)], 178)
                self.assertEqual(reading.value, expected)

    def test_only_explicit_current_codes_are_supported(self):
        # w1 is past weather; text and the forecast-style icon never override w.
        for code, status in (
            (21, "quality_rejected"),
            (2, "quality_rejected"),
            (0, "quality_rejected"),
            (None, "null"),
            (True, "quality_rejected"),
            ("80", "quality_rejected"),
        ):
            with self.subTest(code=code):
                reading = parse_present_weather([dict(SHOWERS, w=code, icon="Rain")], 1)
                self.assertIsNone(reading.value)
                self.assertEqual(reading.result, status)
        self.assertEqual(
            parse_present_weather(
                [{k: v for k, v in SHOWERS.items() if k != "w"}], 1
            ).result,
            "missing_field",
        )

    def test_station_identity_and_time_are_required(self):
        self.assertEqual(parse_present_weather([SHOWERS], 1470).result, "omitted")
        with self.assertRaisesRegex(InvalidResponse, "duplicate_station"):
            parse_present_weather([SHOWERS, SHOWERS], 1)
        with self.assertRaisesRegex(InvalidResponse, "invalid_synop_station"):
            parse_present_weather([dict(SHOWERS, type=3)], 1)
        self.assertEqual(
            parse_present_weather([dict(SHOWERS, time="2026-11-24")], 1).result,
            "invalid_time",
        )
