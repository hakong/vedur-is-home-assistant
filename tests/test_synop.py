"""SYNOP present-weather identity, time, and code regressions."""

import json
import unittest
from datetime import UTC, datetime
from pathlib import Path

from tests.test_forecast import HA_AVAILABLE

if HA_AVAILABLE:
    from custom_components.vedur_is.synop import parse_present_weather
    from custom_components.vedur_is.temperature import InvalidResponse

CAPTURE = json.loads(
    (Path(__file__).parent / "fixtures/synop-condition.json").read_text()
)
SHOWERS = CAPTURE["showers"]["row"]
NEARBY = CAPTURE["nearby"]["row"]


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
