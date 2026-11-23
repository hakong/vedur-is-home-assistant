"""Synthetic evidence for the offline checker; no live HTTP or Home Assistant."""

import base64
import json
import tempfile
import unittest
from pathlib import Path

from research.check_live_pilot import check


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
            (root / "provider.jsonl").write_text(
                "".join(
                    json.dumps(reply) + "\n"
                    for reply in (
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
                    )
                )
            )
            (root / "home-assistant.jsonl").write_text(
                "".join(
                    json.dumps(s) + "\n"
                    for s in (sample(6, 4, "2.1"), sample(30, 7, "2.0"))
                )
                + "{"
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
