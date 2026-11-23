"""Synthetic request-ledger regressions for the website rain comparison."""

import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from research.collector import Archive
from research.plan import make_config
from research.rain_comparison import detail_total, epoch, iso, replay

END = epoch("2026-11-23T06:00:00Z")


def readings(station=1474):
    return [
        {
            "station": station,
            "observationTime": iso(END - i * 600),
            "precipitation": 0.1,
        }
        for i in range(6)
    ]


class RainComparisonTests(unittest.TestCase):
    def test_exact_complete_window_only(self):
        rows = readings()
        self.assertEqual(detail_total(rows, 1474, END), ("amount", 0.6))
        self.assertEqual(detail_total(rows, 1474, END + 3600), ("invalid_rows", None))
        self.assertEqual(detail_total(rows, 1, END), ("invalid_rows", None))
        self.assertEqual(
            detail_total(rows[:-1] + rows[:1], 1474, END), ("invalid_rows", None)
        )
        self.assertEqual(detail_total(rows[:-1], 1474, END), ("incomplete", None))
        rows[0]["precipitation"] = None
        self.assertEqual(detail_total(rows, 1474, END), ("incomplete", None))

    def test_replay_distinguishes_tied_later_detail_early_zero_and_official_null(self):
        config = make_config([{"station_id": 1474, "type": "sj"}])
        config["jobs"] = [
            *[
                job
                for job in config["jobs"]
                if job["id"] in ("official_hour", "gott_details_previous_1474")
            ],
            {
                "id": "website_observation_page_plus07_1474",
                "kind": "website_observation_page",
                "url": "https://www.vedur.is/",
                "station_ids": [1474],
            },
        ]
        jobs = {job["id"]: job for job in config["jobs"]}
        with (
            tempfile.TemporaryDirectory() as directory,
            closing(Archive(directory, config)) as archive,
        ):

            def send(job_id, got, data):
                job = jobs[job_id]
                url = job["url"]
                if job_id.startswith("gott_details"):
                    url += "&hour=2026-11-23T06%3A00%3A00"
                request_id = archive.db.execute(
                    "INSERT INTO requests(job_id,scheduled_at,started,url) VALUES (?,?,?,?)",
                    (job_id, got, got, url),
                ).lastrowid
                archive.record(
                    request_id,
                    job,
                    {
                        "started": got,
                        "finished": got,
                        "elapsed": 0,
                        "url": url,
                        "final_url": url,
                        "status": 200,
                        "headers": {},
                        "body": json.dumps(data).encode(),
                        "error": None,
                        "truncated": False,
                    },
                )

            def table(rain):
                return {
                    "pageProps": {
                        "stationObservation": {
                            "stationId": 1474,
                            "dailyObservations": [
                                {
                                    "hourlyObservations": [
                                        {
                                            "observationTime": iso(END),
                                            "precipitation": rain,
                                        },
                                        {
                                            "observationTime": iso(END + 600),
                                            "precipitation": 6,
                                        },
                                    ]
                                }
                            ],
                        }
                    }
                }

            send(
                "official_hour",
                END + 60,
                [
                    {
                        "station": 1474,
                        "time": iso(END),
                        "r": None,
                        "count_measurements": 6,
                    }
                ],
            )
            send("website_observation_page_plus07_1474", END + 420, table(0))
            send("gott_details_previous_1474", END + 420, readings())
            send("website_observation_page_plus07_1474", END + 1920, table(0.6))
            root = Path(directory)
            summary, rows, timeline = replay(root / "index.sqlite3", root, since=END)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["website_table_first_mm"], 0)
        self.assertEqual(rows[0]["website_table_last_mm"], 0.6)
        self.assertEqual(rows[0]["first_table_vs_detail"], "unverified_at_receipt")
        self.assertEqual(rows[0]["official_hour_last_state"], "null")
        self.assertEqual(summary["comparisons"]["later_detail_differs"], 1)
        self.assertEqual(summary["comparisons"]["website_table:zero_to_wet_hours"], 1)
        self.assertEqual(
            [e["request_id"] for e in timeline if e["source"] == "website_table"],
            [2, 4],
        )
