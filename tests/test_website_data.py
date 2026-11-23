"""Coverage, provider page indexing and website build rollover."""

import json
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from research import rain_timing, website_data
from research.collector import Archive
from research.indexing import extract
from research.plan import make_config
from research.report import export_body


def discovery_body(build):
    data = json.dumps({"buildId": build, "page": "/vedur/athuganir/[stationId]"})
    return (
        f'<script type="application/json" id="__NEXT_DATA__">{data}</script>'.encode()
    )


class WebsiteDataTests(unittest.TestCase):
    def test_campaign_jobs_cover_all_physical_and_virtual_products(self):
        stations = json.loads(
            (Path(__file__).parents[1] / "research/stations.json").read_text()
        )
        config = make_config(stations)
        physical = {s["station_id"] for s in stations if s["type"] != "virtual"}
        all_ids = {s["station_id"] for s in stations}
        with (
            tempfile.TemporaryDirectory() as directory,
            closing(Archive(directory, config)) as archive,
        ):
            rain_timing.install(archive)
            rain_timing.install_coverage(archive)
            rain_timing.install_coverage(archive)
            jobs = [
                json.loads(row[0])
                for row in archive.db.execute("SELECT definition FROM jobs")
            ]
            self.assertEqual(
                archive.db.execute(
                    "SELECT count(*) FROM events WHERE kind='rain_coverage_enabled'"
                ).fetchone()[0],
                1,
            )
            for tag in ("plus05", "plus15", "plus30", "current", "final"):
                self.assertEqual(
                    {
                        j["station_ids"][0]
                        for j in jobs
                        if j["id"].startswith(f"gott_details_{tag}_")
                    },
                    physical,
                )
            obs = [j for j in jobs if j["kind"] == "website_observation_page"]
            self.assertEqual(len(obs), len(physical) * 3)
            self.assertEqual({j["station_ids"][0] for j in obs}, physical)
            self.assertEqual(
                {
                    j["station_ids"][0]
                    for j in jobs
                    if j["kind"] == "website_forecast_page"
                },
                all_ids,
            )
            start = datetime(2026, 11, 23, 0, 0, tzinfo=UTC).timestamp()
            slots = [
                rain_timing.utc_slot(j, start) - start
                for j in obs
                if j["station_ids"] == [1]
            ]
            self.assertEqual(sorted(slots), [7 * 60, 3600 + 17 * 60, 7200 + 32 * 60])

    def test_observation_page_preserves_amount_kinds_and_distinct_latest_product(self):
        payload = {
            "pageProps": {
                "stationId": "1",
                "stationObservation": {
                    "stationId": 1,
                    "dailyObservations": [
                        {
                            "observationDate": "2026-11-23T00:00:00",
                            "hourlyObservations": [
                                {
                                    "observationTime": "2026-11-23T06:00:00",
                                    "precipitation": 6.3,
                                },
                                {
                                    "observationTime": "2026-11-23T07:00:00",
                                    "precipitation": 0,
                                },
                                {
                                    "observationTime": "2026-11-23T08:00:00",
                                    "precipitation": None,
                                },
                            ],
                        }
                    ],
                },
                "latestObservation": {
                    "observationTime": "2026-11-23T08:30:00",
                    "precipitation": 0.2,
                },
            }
        }
        job = {"kind": "website_observation_page", "station_ids": [1]}
        results = extract(job, json.dumps(payload).encode())
        self.assertEqual(
            [r[3]["provider_product"] for r in results],
            ["hourlyObservations", "dailyObservations", "latestObservation"],
        )
        self.assertEqual(
            results[0][3]["fields"]["precipitation"], {"present": 2, "null": 1}
        )
        self.assertEqual(results[0][3]["last_time_utc"], "2026-11-23T08:00:00+00:00")
        self.assertNotIn("record", results[1][3])
        self.assertEqual(results[2][3]["record"]["precipitation"], 0.2)
        with self.assertRaisesRegex(ValueError, "Wrong website page station"):
            extract(dict(job, station_ids=[1474]), json.dumps(payload).encode())

    def test_forecast_page_indexes_virtual_location_and_valid_times(self):
        job = {"kind": "website_forecast_page", "station_ids": [9012]}
        payload = {
            "pageProps": {
                "stationForecast": {
                    "stationId": 9012,
                    "dailyForecasts": [
                        {
                            "forecastDate": "2026-11-23",
                            "precipitation": 6.5,
                            "hourlyForecasts": [
                                {
                                    "forecastTime": "2026-11-24T00:00:00",
                                    "precipitation": 6.5,
                                }
                            ],
                        }
                    ],
                }
            }
        }
        hourly, daily = extract(job, json.dumps(payload).encode())
        self.assertEqual(hourly[2], "2026-11-24T00:00:00+00:00")
        self.assertEqual(daily[2], "2026-11-23T00:00:00+00:00")
        self.assertTrue(extract(job, b'{"notFound":true}')[0][3]["page_missing"])

    def test_build_changes_without_hardcoding_and_keeps_raw_responses(self):
        options = make_config([{"station_id": 1, "type": "sk"}])
        options["jobs"] = rain_timing.coverage_jobs(options["stations"], set())
        with (
            tempfile.TemporaryDirectory() as directory,
            closing(Archive(directory, options)) as archive,
        ):
            job, page = options["jobs"][:2]
            self.assertIsNone(website_data.resolve_job(archive, page))
            for n, build in enumerate(("build-One", "../../bad", "build-Two"), 1):
                with archive.db:
                    request = archive.db.execute(
                        "INSERT INTO requests(job_id,scheduled_at,started,url) VALUES (?,?,?,?)",
                        (job["id"], n, n, job["url"]),
                    ).lastrowid
                body = discovery_body(build)
                result = {
                    "started": n,
                    "finished": n,
                    "elapsed": 0,
                    "url": job["url"],
                    "final_url": job["url"],
                    "status": 200,
                    "headers": {},
                    "body": body,
                    "error": None,
                    "truncated": False,
                }
                error = archive.record(request, job, result)
                self.assertEqual(export_body(directory, request), body)
                resolved = website_data.resolve_job(archive, page)
                if build == "../../bad":
                    self.assertIn("Invalid website build ID", error)
                    self.assertIn("/build-One/", resolved["url"])
                else:
                    self.assertIsNone(error)
                    self.assertIn(f"/{build}/", resolved["url"])
            change = archive.db.execute(
                "SELECT detail FROM events WHERE kind='website_build_changed' ORDER BY at DESC LIMIT 1"
            ).fetchone()
            self.assertEqual(json.loads(change[0])["new"], "build-Two")
