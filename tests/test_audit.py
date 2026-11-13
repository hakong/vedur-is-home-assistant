"""Challenge the evidence audit with captured cases and labelled synthetic faults."""

import gzip
import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from research.audit import (
    TemperatureTimeline,
    audit,
    finite_number,
    temperature_records,
    verified_body,
)
from research.collector import Archive
from research.plan import make_config

CASES = json.loads((Path(__file__).parent / "fixtures/review_cases.json").read_text())


def records(name):
    case = CASES[name]
    return list(temperature_records(case["kind"], case["body"]))


def raw(name):
    payload = json.loads(CASES[name]["body"])
    return payload[0] if isinstance(payload, list) else payload


def replay(names):
    timeline = TemperatureTimeline()
    for name in names:
        case = CASES[name]
        _, time, temperature, valid = records(name)[0]
        timeline.add(
            started=case["started"],
            finished=case["finished"],
            request=case["request"],
            raw_time=time,
            value=temperature,
            valid=valid,
        )
    return timeline.result()


class CapturedEvidenceTests(unittest.TestCase):
    """These establish observed behaviour, not a guarantee of all future responses."""

    def test_ten_minute_temperature_arrives_after_wind(self):
        before, after = raw("partial_ten_minute"), raw("completed_ten_minute")
        self.assertEqual(before["time"], after["time"])
        self.assertIsNone(before["t"])
        self.assertEqual(after["t"], 10.1)
        self.assertEqual(before["f"], after["f"])
        result = replay(["partial_ten_minute", "completed_ten_minute"])
        self.assertEqual(result["temperature_arrives_after_record"], 1)
        self.assertEqual(result["first_numeric_seen_age_minutes"]["count"], 1)
        self.assertGreater(result["first_numeric_seen_age_minutes"]["min"], 8)

    def test_hour_labels_are_provisional_before_the_hour_finishes(self):
        result = replay(["hour_one", "hour_two", "hour_three"])
        self.assertEqual(result["distinct_record_times"], 1)
        self.assertEqual(result["temperature_changes_same_timestamp"], 2)
        self.assertEqual(result["future_temperature_timestamp"], 3)
        self.assertEqual(
            [
                raw(name)["count_measurements"]
                for name in ("hour_one", "hour_two", "hour_three")
            ],
            [1, 2, 3],
        )

    def test_xml_placeholder_is_not_a_temperature_even_with_a_time(self):
        _, stamp, value, valid = records("xml_placeholder")[0]
        self.assertIsNotNone(stamp)
        self.assertFalse(valid)
        self.assertIsNone(finite_number(value))
        result = replay(["xml_placeholder"])
        self.assertEqual(result["invalid_provider_record_or_time"], 1)
        self.assertEqual(result["distinct_numeric_temperature_times"], 0)

    def test_valid_xml_temperature_is_numeric(self):
        result = replay(["xml_valid"])
        self.assertEqual(result["numeric_temperature"], 1)
        self.assertEqual(result["latest_returned"]["temperature"], 4.9)

    def test_year_2140_is_evidence_of_an_anomaly_not_current_weather(self):
        result = replay(["future_raw"])
        self.assertEqual(result["future_record_timestamp"], 1)
        self.assertEqual(result["latest_returned"]["raw_time"], "2140-01-01T11:30:00")
        self.assertEqual(result["distinct_numeric_temperature_times"], 0)

    def test_equal_timestamp_does_not_make_gust_periods_equal(self):
        ten, hour, gott = raw("ten_minute"), raw("hour_gust"), raw("gott_gust")
        self.assertEqual(ten["time"], hour["time"])
        self.assertEqual(ten["time"], gott["observationTime"])
        self.assertEqual(ten["fg"], 0.8)
        self.assertEqual(hour["fg"], 1.4)
        self.assertEqual(gott["maxWindGust"], 1.4)
        self.assertIn("over 10 min", raw("ten_minute_definitions")["fg"])
        self.assertIn("past hour", raw("hour_definitions")["fg"])

    def test_precipitation_counter_and_period_amount_are_different(self):
        self.assertIsNone(raw("ten_minute")["r"])
        self.assertEqual(raw("ten_minute")["r_raw"], 361.83)
        self.assertIn("10-min total", raw("ten_minute_definitions")["r"])
        self.assertIn("1-hr total", raw("hour_definitions")["r"])

    def test_gott_null_and_batch_zero_are_preserved_as_disagreement(self):
        individual, batch = raw("gott_null_rain"), raw("batch_zero_rain")
        self.assertEqual(individual["station"], batch["stationId"])
        self.assertEqual(individual["observationTime"], batch["lastObservationTime"])
        self.assertIsNone(individual["precipitation"])
        self.assertEqual(batch["precipitation"], 0)
        self.assertNotIn("temperature", batch)

    def test_successful_http_status_does_not_hide_provider_errors(self):
        for name in ("gott_no_data", "gott_server_error"):
            with self.subTest(name=name):
                self.assertEqual(CASES[name]["status"], 200)
                with self.assertRaisesRegex(ValueError, "Provider error"):
                    list(temperature_records("gott_observation", CASES[name]["body"]))

    def test_visibility_and_cloud_cover_can_be_codes(self):
        synop, gott = raw("synop_codes"), raw("gott_manual_codes")
        self.assertEqual(synop["v"], gott["visibility"])
        self.assertEqual(gott["visibility"], 65)
        self.assertEqual(synop["v_txt_en"], "15 km")
        self.assertEqual(gott["cloudCover"], 8)
        self.assertEqual(synop["n_txt_en"], "8 oktas, Overcast")

    def test_midnight_iso_time_differs_from_date_components(self):
        row = raw("synop_codes")
        self.assertEqual(row["hour"], 24)
        self.assertEqual(row["day"], 1)
        self.assertEqual(row["time"], "2026-11-02T00:00:00")


class SyntheticAuditTests(unittest.TestCase):
    def test_age_sensitivity_counts_repeats_but_excludes_future_measurements(self):
        timeline = TemperatureTimeline(ages=[-1, 0, 15, 15, 15.01, 30, 60, 90, 1000])
        self.assertEqual(
            timeline.result()["numeric_polls_within_age_minutes"],
            {"15": 3, "30": 5, "60": 6, "90": 7},
        )

    def test_invalid_xml_flag_overrides_even_a_numeric_temperature(self):
        body = (
            '<observations><station id="1474" valid="0">'
            "<time>2026-11-01T00:00:00</time><T>10</T></station></observations>"
        )
        _, stamp, value, valid = next(temperature_records("xml_obs", body))
        timeline = TemperatureTimeline()
        timeline.add(
            started=0, finished=1, request=1, raw_time=stamp, value=value, valid=valid
        )
        self.assertEqual(timeline.result()["distinct_numeric_temperature_times"], 0)

    def test_invalid_and_missing_are_not_zero(self):
        for value in (None, "", "?", True, False, "NaN", "Infinity", [], {}):
            with self.subTest(value=value):
                self.assertIsNone(finite_number(value))
        self.assertEqual(finite_number(0), 0)
        self.assertEqual(finite_number("0.0"), 0)

    def test_repeated_body_after_a_revision_stays_a_distinct_poll(self):
        timeline = TemperatureTimeline()
        base = datetime(2026, 11, 1, tzinfo=UTC).timestamp()
        for index, value in enumerate((1, 2, 1)):
            timeline.add(
                started=base + index * 300,
                finished=base + index * 300 + 1,
                request=index,
                raw_time="2026-11-01T00:00:00",
                value=value,
                valid=True,
            )
        result = timeline.result()
        self.assertEqual(result["temperature_changes_same_timestamp"], 2)
        self.assertEqual(result["latest_returned"]["temperature"], 1)
        self.assertEqual(result["poll_temperature_age_minutes"]["count"], 3)
        self.assertGreater(result["poll_temperature_age_minutes"]["max"], 10)
        self.assertEqual(result["first_numeric_seen_age_minutes"]["count"], 0)

    def test_new_null_does_not_reuse_previous_temperature(self):
        timeline = TemperatureTimeline()
        for index, value in enumerate((5, None)):
            timeline.add(
                started=index,
                finished=index + 0.5,
                request=index,
                raw_time=f"2026-11-01T00:{index}0:00",
                value=value,
                valid=True,
            )
        self.assertIsNone(timeline.result()["latest_returned"]["temperature"])

    def test_checksum_and_size_are_verified(self):
        raw_body = b'{"temperature": 0}'
        digest = hashlib.sha256(raw_body).hexdigest()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "body.gz").write_bytes(gzip.compress(raw_body))
            self.assertEqual(
                verified_body(root, "body.gz", digest, len(raw_body)), raw_body
            )
            for sha, size in (("0" * 64, len(raw_body)), (digest, 1)):
                with self.assertRaises(ValueError):
                    verified_body(root, "body.gz", sha, size)

    def test_replay_counts_missing_stations_and_skips_failed_requests(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = make_config(
                [{"station_id": 1474, "type": "sj"}, {"station_id": 3470, "type": "sj"}]
            )
            config["jobs"] = [j for j in config["jobs"] if j["id"] == "official_10min"]
            archive = Archive(root, config)
            job = config["jobs"][0]
            for index, status in enumerate((200, 503, 200)):
                at = 1793577600 + index * 300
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
            result = audit(root / "index.sqlite3", root)
            profiles = {x["station"]: x for x in result["temperature_profiles"]}
            self.assertEqual(result["verified_blobs"], 1)
            self.assertEqual(result["outcomes"]["HTTP_503_provider_None"], 1)
            self.assertEqual(profiles["1474"]["numeric_temperature"], 2)
            self.assertEqual(profiles["3470"]["omitted_rows"], 2)
            self.assertEqual(profiles["3470"]["request_attempts"], 3)
            self.assertEqual(profiles["3470"]["distinct_record_times"], 0)
