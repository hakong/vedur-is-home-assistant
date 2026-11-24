"""Synthetic evidence for the offline checker; no live HTTP or Home Assistant."""

import base64
import json
import tempfile
import unittest
from pathlib import Path

from research.check_live_pilot import check


def capture(root, provider, samples):
    for label, events in (
        ("provider", provider),
        ("home-assistant", samples),
    ):
        (root / f"{label}.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in events) + "{"
        )


def time(minute):
    return f"2026-11-23T18:{minute:02}:00+00:00"


def response(received, payload):
    return {
        "url": "https://api.vedur.is/weather/observations/aws/10min/latest?station_id=1474",
        "status": 200,
        "body_complete": True,
        "finished_utc": time(received),
        "decoded_body_b64": base64.b64encode(payload).decode(),
    }


class PilotCheckTests(unittest.TestCase):
    def test_keeps_correction_in_its_receipt_order_and_finds_expired_values(self):
        attributes = {
            "source_product": "official_aws_10min",
            "source_field": "t",
            "station_id": 1474,
            "unit_of_measurement": "°C",
            "data_status": "current",
            "observation_time": time(0),
            "expires_at": time(30),
        }

        def sample(when, updated, value):
            return {
                "recorded_utc": time(when),
                "states": {
                    "sensor.temp": {
                        "state": value,
                        "last_updated": time(updated),
                        "attributes": attributes,
                    },
                    "weather.empty": {"state": "unavailable", "attributes": {}},
                    "weather.nonempty": {"state": "unknown", "attributes": {}},
                },
                "forecasts": {
                    "weather.empty": {"service_error": "unavailable"},
                    "weather.nonempty": {"service_error": "unexpected call failure"},
                },
            }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture(
                root,
                (
                    response(
                        2,
                        json.dumps(
                            [{"station": 1474, "time": time(0), "t": 2.1}]
                        ).encode(),
                    ),
                    response(3, b"html service page"),
                    response(
                        5,
                        json.dumps(
                            [{"station": 1474, "time": time(0), "t": 2.5}]
                        ).encode(),
                    ),
                ),
                (sample(6, 4, "2.1"), sample(30, 7, "2.0")),
            )
            result = check(root)

        self.assertEqual(
            result["counts"],
            {
                "unparseable_provider_body": 1,
                "ha_samples": 2,
                "observation_values_matched": 1,
                "unavailable_forecast_service": 2,
                "empty_forecast_samples": 4,
                "unexpected_forecast_service_error": 2,
                "observation_mismatch": 1,
                "observation_past_expiry": 1,
            },
        )
        mismatch = next(
            row
            for row in result["first_discrepancies"]
            if row["kind"] == "observation_mismatch"
        )
        self.assertEqual(mismatch["raw"], 2.5)

    def test_checks_forecast_omissions_icon_units_and_current_separation(self):
        first = "2026-11-23T19:00:00+00:00"
        second = "2026-11-23T20:00:00+00:00"
        raw = [
            {
                "time": first,
                "model": "ig",
                "icon": "ClearSkyNight",
                "temperature": 1.5,
                "dewPoint": 0,
                "humidity": None,
                "windSpeed": 0,
                "windDirection": 120,
                "precipitation": 0,
            },
            {
                "time": second,
                "model": "ig",
                "icon": "NewUnmappedIcon",
                "windSpeed": 1,
                "windDirection": 0,
                "precipitation": 0,
            },
        ]
        provider = response(1, json.dumps({"today": raw, "nextDays": []}).encode())
        provider["url"] = "https://www.vedur.is/api/forecasts/highChart/?stationId=1474"
        forecasts = [
            {
                "datetime": first,
                "condition": "clear-night",
                "temperature": 1.5,
                "dew_point": 0,
                "wind_speed": 0,
            },
            {
                "datetime": second,
                "wind_speed": 3.6,
                "wind_bearing": 0,
                "precipitation": 0,
            },
        ]

        def sample(minute, points, *, nowcast=False):
            return {
                "recorded_utc": time(minute),
                "forecasts": {"weather.test": {"forecast": points}},
                "states": {
                    "weather.test": {
                        "state": "sunny" if nowcast else "unknown",
                        "attributes": {
                            "forecast_station_id": 1474,
                            "last_successful_check": time(2),
                            "wind_speed_unit": "km/h",
                            "temperature_unit": "°C",
                            "precipitation_unit": "mm",
                        },
                    },
                },
            }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture(root, [provider], [sample(3, forecasts)])
            result = check(root)
            self.assertFalse(result["first_discrepancies"])
            self.assertEqual(result["counts"]["forecast_precipitation_unknown"], 1)
            self.assertEqual(result["counts"]["forecast_precipitation_matched"], 1)
            self.assertEqual(result["counts"]["forecast_condition_matched"], 1)

            bad = [
                dict(forecasts[0], condition="sunny", humidity=0, precipitation=0),
                {"datetime": second, "wind_speed": 1, "wind_bearing": 0},
            ]
            capture(root, [provider], [sample(3, bad, nowcast=True)])
            result = check(root)

        self.assertEqual(result["counts"]["forecast_used_as_current_weather"], 1)
        self.assertCountEqual(
            [d["field"] for d in result["first_discrepancies"] if "field" in d],
            ["condition", "humidity", "precipitation", "precipitation", "wind_speed"],
        )

    def test_clear_cap_feed_is_distinct_from_an_unverified_count(self):
        provider = response(1, b"")
        provider.update(
            url="https://api.vedur.is/cap/capbroker/active/category/Met",
            status=204,
            body_complete=False,
        )

        def sample(minute, value):
            return {
                "recorded_utc": time(minute),
                "forecasts": {},
                "states": {
                    "sensor.alerts": {
                        "state": value,
                        "attributes": {
                            "source_product": "imo_cap_met",
                            "last_successful_response": time(2),
                            "alerts": [],
                        },
                    },
                },
            }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture(root, [provider], [sample(3, "0"), sample(4, "1")])
            result = check(root)
        self.assertEqual(result["counts"]["empty_cap_count_matched"], 1)
        self.assertEqual(result["counts"]["empty_cap_count_mismatch"], 1)
