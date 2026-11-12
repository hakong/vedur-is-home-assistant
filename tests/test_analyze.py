"""Check research denominators, revision handling and missing-value comparisons."""

import json
from pathlib import Path
import tempfile
import unittest

from research.analyze import Profile, analyze, compare, epoch, numeric
from research.collector import Archive
from research.plan import make_config


class AnalysisTests(unittest.TestCase):
    def test_zero_is_numeric_and_missing_or_boolean_is_not(self):
        self.assertEqual(numeric("0"), 0)
        for value in (None, "", "?", True, "NaN", "Infinity"):
            self.assertIsNone(numeric(value))

    def test_repeated_record_updates_last_seen_without_inflating_versions(self):
        p = Profile()
        a = dict(time="2026-11-01T00:10:00", t=0, created_time="2026-11-01T00:11:00")
        p.add(a, "time", 100, 110, 3, 1, False)
        p.add({**a, "t": 1}, "time", 120, 130, 1, 2, False)
        p.add(a, "time", 140, 150, 1, 3, False)
        self.assertEqual(p.rows, 2)
        self.assertEqual(p.times[epoch(a["time"])]["core"]["temperature"], 0)
        self.assertEqual(p.latest[3]["temperature"], 0)
        self.assertEqual(p.poll_records, 5)

    def test_creation_timestamp_alone_is_not_a_measurement_revision(self):
        p = Profile()
        for index in range(2):
            p.add(
                dict(
                    time="2026-11-01T00:10:00",
                    t=1,
                    created_time=f"2026-11-01T00:1{index}:00",
                ),
                "time",
                100 + index,
                100 + index,
                1,
                index,
                False,
            )
        self.assertEqual(len(next(iter(p.times.values()))["hashes"]), 1)

    def test_missing_is_not_a_zero_comparison(self):
        fields = ["temperature"]
        result = compare(
            {("1474", 0): {"temperature": None}},
            {("1474", 0): {"temperature": 0}},
            fields,
        )
        self.assertEqual(result["temperature"]["absolute_delta"]["n"], 0)
        self.assertEqual(result["temperature"]["missing"], 1)

    def test_snapshot_profiles_omitted_stations_and_cached_records(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = make_config(
                [dict(station_id=1474, type="sj"), dict(station_id=3470, type="sj")]
            )
            config["jobs"] = [
                j
                for j in config["jobs"]
                if j["id"]
                in {"official_10min", "gott_latest_1474", "gott_forecast_1474"}
            ]
            archive = Archive(root, config)
            count = 0

            def record(job_id, payload):
                nonlocal count
                count += 1
                job = next(j for j in config["jobs"] if j["id"] == job_id)
                at = epoch("2026-11-01T01:00:00") + count * 60
                cursor = archive.db.execute(
                    "INSERT INTO requests(job_id,scheduled_at,started,url) VALUES (?,?,?,?)",
                    (job_id, at, at, job["url"]),
                )
                archive.record(
                    cursor.lastrowid,
                    job,
                    dict(
                        body=json.dumps(payload).encode(),
                        status=200,
                        error=None,
                        started=at,
                        finished=at + 1,
                        elapsed=1,
                        headers={},
                        url=job["url"],
                        final_url=job["url"],
                        truncated=False,
                    ),
                )

            row = dict(station=1474, time="2026-11-01T00:10:00", t=0, rh=None, r=0)
            record("official_10min", [row])
            record("official_10min", [row])
            record("official_10min", [{**row, "t": 1}])
            record(
                "gott_latest_1474",
                dict(
                    station=1474,
                    observationTime=row["time"],
                    temperature=0,
                    precipitation=0,
                ),
            )
            record(
                "gott_forecast_1474",
                dict(
                    today=[],
                    nextDays=[
                        dict(time="2026-11-02T00:00:00", temperature=2, model="ig")
                    ],
                ),
            )
            record(
                "gott_latest_1474",
                dict(
                    title="Not Found",
                    status=404,
                    type="about:blank",
                    detail="No observations found for station",
                ),
            )
            archive.db.execute(
                "UPDATE requests SET provider_status=NULL,provider_error=NULL WHERE id=?",
                (count,),
            )
            archive.db.commit()
            archive.close()
            out = root / "analysis"
            analyze(root / "index.sqlite3", root, out)
            profiles = json.loads((out / "station-products.json").read_text())
            observed = next(
                p
                for p in profiles
                if p["product"] == "official_10min" and p["station"] == "1474"
            )
            omitted = next(
                p
                for p in profiles
                if p["product"] == "official_10min" and p["station"] == "3470"
            )
            self.assertEqual(observed["requested_responses"], 3)
            self.assertEqual(observed["responses_returning_station"], 3)
            self.assertEqual(observed["distinct_record_versions"], 2)
            self.assertEqual(observed["revised_timestamps"], 1)
            self.assertEqual(omitted["responses_returning_station"], 0)
            self.assertEqual(omitted["requested_responses"], 3)
            fields = json.loads((out / "fields.json").read_text())
            humidity = next(
                f
                for f in fields
                if f["product"] == "official_10min" and f["field"] == "rh"
            )
            self.assertEqual(humidity["states"], {"null": 2})
            self.assertEqual(humidity["numeric"], {"n": 0})
            self.assertEqual(json.loads((out / "analysis-errors.json").read_text()), [])
            self.assertEqual(
                len(json.loads((out / "legacy-provider-errors.json").read_text())), 1
            )
