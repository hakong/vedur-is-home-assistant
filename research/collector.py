"""Bounded, restartable API collector using only the Python standard library."""

import argparse
import fcntl
import gzip
import hashlib
import json
import logging
import shutil
import signal
import sqlite3
import sys
import time
import zlib
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import cap, rain_timing, website_data
from .indexing import ProviderError, extract

LOG = logging.getLogger("vedur-research")
WEBSITE_HOSTS = {"vedur.is", "www.vedur.is", "gottvedur.is", "www.gottvedur.is"}
HOSTS = {"api.vedur.is", "xmlweather.vedur.is"} | WEBSITE_HOSTS
HEADERS = {
    "date",
    "age",
    "cache-control",
    "etag",
    "expires",
    "last-modified",
    "retry-after",
    "content-type",
    "content-encoding",
    "content-length",
    "server",
    "via",
    "x-cache",
    "x-nextjs-cache",
    "x-vi-api-version",
    "location",
}
STOP = False


def utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def valid_url(url):
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname in HOSTS
        and parsed.port in (None, 443)
        and not parsed.username
        and not parsed.password
    )


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if not valid_url(newurl):
            raise ValueError("Redirect outside configured HTTPS weather providers")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def retry_after(value, now):
    if not value:
        return 0.0
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return max(0.0, parsed.timestamp() - now)
        except (ValueError, TypeError, OverflowError):
            return 0.0


def next_slot(due, interval, now):
    """Keep a job's phase without replaying missed requests after downtime."""
    return due + max(1, int((now - due) // interval) + 1) * interval


def failure_delay(failures):
    return min(3600, 300 * 2 ** min(max(0, failures - 1), 4))


def missing_observation(job, result):
    """Recognize the website's no-data envelope, not arbitrary 404s."""
    return (
        job["kind"] in {"gott_observation", "detail"}
        and urlsplit(job["url"]).hostname in WEBSITE_HOSTS
        and result["status"] == 200
        and not result["error"]
        and result.get("provider_status") == 404
        and result.get("provider_error") == "No observations found for station"
    )


def request_url(job, now):
    if job.get("cap_lookback_days") is not None:
        end = datetime.fromtimestamp(now, timezone.utc).date()
        return cap.history_url(end - timedelta(days=job["cap_lookback_days"]), end)
    if job.get("hour_offset") is None:
        return job["url"]
    hour = datetime.fromtimestamp(now, timezone.utc).replace(
        minute=0, second=0, microsecond=0
    )
    hour += timedelta(hours=job["hour_offset"])
    return job["url"] + "&" + urlencode({"hour": hour.strftime("%Y-%m-%dT%H:%M:%S")})


def download(job, config, *, scheduled_at=None):
    started = time.time()
    monotonic_start = time.monotonic()
    url = request_url(job, started if scheduled_at is None else scheduled_at)
    result = dict(
        started=started,
        finished=started,
        elapsed=0,
        url=url,
        final_url=url,
        status=None,
        headers={},
        body=b"",
        error=None,
        truncated=False,
    )
    headers = {"User-Agent": config["user_agent"], "Accept-Encoding": "identity"}
    payload = None
    if job.get("body") is not None:
        payload = json.dumps(job["body"]).encode()
        headers["Content-Type"] = "application/json"
    request = Request(url, data=payload, headers=headers)
    limit = config["maximum_response_bytes"]
    try:
        try:
            response = build_opener(SafeRedirect()).open(
                request, timeout=config["timeout_seconds"]
            )
        except HTTPError as error:
            response = error
        with response:
            result.update(
                status=response.code,
                final_url=response.url,
                headers={
                    key.lower(): value
                    for key, value in response.headers.items()
                    if key.lower() in HEADERS
                },
            )
            chunks = bytearray()
            size = 0
            while size <= limit:
                chunk = response.read(min(65536, limit + 1 - size))
                if not chunk:
                    break
                chunks.extend(chunk)
                size += len(chunk)
                result["body"] = bytes(chunks)
                if time.monotonic() - monotonic_start > 45:
                    raise TimeoutError("Response exceeded total read budget")
            result["body"] = bytes(chunks[:limit])
            result["truncated"] = size > limit
            if result["truncated"]:
                result["error"] = "Response exceeds configured size limit"
    except (URLError, OSError, ValueError, TimeoutError) as error:
        result["error"] = f"{type(error).__name__}: {error}"
    result.update(finished=time.time(), elapsed=time.monotonic() - monotonic_start)
    return result


def parse_body(result, limit):
    body = result["body"]
    encoding = result["headers"].get("content-encoding", "").lower()
    if encoding in {"gzip", "deflate"}:
        decoder = zlib.decompressobj(31 if encoding == "gzip" else 15)
        body = decoder.decompress(body, limit + 1)
        if len(body) > limit or not decoder.eof:
            raise ValueError("Encoded response exceeds limit or is incomplete")
    elif encoding not in {"", "identity"}:
        raise ValueError("Unsupported content encoding: " + encoding)
    return body


class Archive:
    def __init__(self, directory, config):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = (self.directory / "collector.lock").open("a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.close()
            raise RuntimeError("Another collector already owns this archive") from None
        self.db = sqlite3.connect(self.directory / "index.sqlite3")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, definition TEXT NOT NULL, next_due REAL NOT NULL, failures INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS hosts(host TEXT PRIMARY KEY, blocked_until REAL NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0, factor INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS blobs(sha256 TEXT PRIMARY KEY, path TEXT NOT NULL, raw_bytes INTEGER NOT NULL, stored_bytes INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), scheduled_at REAL NOT NULL, started REAL NOT NULL, finished REAL, elapsed REAL, url TEXT NOT NULL, final_url TEXT, status INTEGER, headers TEXT, blob_sha256 TEXT REFERENCES blobs(sha256), body_bytes INTEGER, error TEXT, parser_error TEXT, truncated INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX IF NOT EXISTS requests_job_time ON requests(job_id, started);
            CREATE TABLE IF NOT EXISTS samples(id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES requests(id), station_id TEXT NOT NULL, time_raw TEXT, time_utc TEXT, summary TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS samples_station_time ON samples(station_id,time_utc);
            CREATE INDEX IF NOT EXISTS samples_request ON samples(request_id);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS cap_snapshots(request_id INTEGER PRIMARY KEY REFERENCES requests(id), record_count INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS cap_records(id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES requests(id), sender TEXT NOT NULL, identifier TEXT NOT NULL, sent TEXT NOT NULL, record TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS cap_records_identity ON cap_records(sender,identifier,sent);
        """)
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(requests)")}
        for name, kind in (("provider_status", "INTEGER"), ("provider_error", "TEXT")):
            if name not in columns:
                self.db.execute(f"ALTER TABLE requests ADD COLUMN {name} {kind}")
        self.config = config
        encoded = json.dumps(config, sort_keys=True).encode()
        digest = hashlib.sha256(encoded).hexdigest()
        previous = self.db.execute(
            "SELECT value FROM meta WHERE key='config_sha256'"
        ).fetchone()
        if previous and previous[0] != digest:
            self.close()
            raise ValueError("Configuration changed: use a new campaign directory")
        if not previous:
            start = time.time()
            self.db.executemany(
                "INSERT INTO meta VALUES (?,?)",
                [
                    ("schema_version", "1"),
                    ("config_sha256", digest),
                    ("config", encoded.decode()),
                    ("started", str(start)),
                    ("stop_at", str(start + config["duration_days"] * 86400)),
                ],
            )
            # Cold start gathers one pass, spaced globally; subsequent slots
            # retain each job's phase. Restarts reuse these persisted deadlines.
            for index, job in enumerate(config["jobs"]):
                self.db.execute(
                    "INSERT INTO jobs(id,definition,next_due) VALUES (?,?,?)",
                    (
                        job["id"],
                        json.dumps(job),
                        start + index * config["minimum_request_gap_seconds"],
                    ),
                )
                self.db.execute(
                    "INSERT OR IGNORE INTO hosts(host) VALUES (?)",
                    (urlsplit(job["url"]).hostname,),
                )
        self.restore_observation_sampling()
        self.restore_official_routes()
        self.db.execute(
            "UPDATE requests SET error='Collector interrupted before completion',finished=? WHERE finished IS NULL",
            (time.time(),),
        )
        self.event(
            "start",
            {
                "code_sha256": {
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in Path(__file__).parent.glob("*.py")
                }
            },
        )
        self.db.commit()

    def event(self, kind, detail):
        self.db.execute(
            "INSERT INTO events(at,kind,detail) VALUES (?,?,?)",
            (time.time(), kind, json.dumps(detail)),
        )

    def restore_observation_sampling(self):
        """Release legacy no-data backoffs once, preserving the evidence ledger."""
        policy = "observation_no_data_normal_cadence_v1"
        if self.db.execute("SELECT 1 FROM meta WHERE key=?", (policy,)).fetchone():
            return
        now = time.time()
        affected = []
        for row in self.db.execute("SELECT * FROM jobs").fetchall():
            job = json.loads(row["definition"])
            latest = self.db.execute(
                "SELECT * FROM requests WHERE job_id=? ORDER BY id DESC LIMIT 1",
                (row["id"],),
            ).fetchone()
            if (
                latest is None
                or latest["parser_error"]
                or not missing_observation(job, dict(latest))
                or row["next_due"] <= now
            ):
                continue
            due = min(
                row["next_due"],
                now + len(affected) * self.config["minimum_request_gap_seconds"],
            )
            due = max(
                due,
                latest["finished"]
                + retry_after(
                    json.loads(latest["headers"]).get("retry-after"), latest["finished"]
                ),
            )
            self.db.execute("UPDATE jobs SET next_due=? WHERE id=?", (due, row["id"]))
            affected.append(
                dict(
                    job_id=row["id"],
                    last_request_id=latest["id"],
                    last_response_at=latest["finished"],
                    previous_next_due=row["next_due"],
                    restored_next_due=due,
                )
            )
        self.db.execute("INSERT INTO meta VALUES (?,?)", (policy, str(now)))
        self.event(
            "observation_sampling_policy",
            dict(
                policy=policy,
                previous="Six-hour delay for provider 404 responses",
                current="Known no-observation envelopes retain normal job cadence",
                affected_jobs=affected,
            ),
        )

    def unexpected_official_404(self, job, result):
        url = urlsplit(job["url"])
        return (
            result["status"] == 404
            and not result["error"]
            and job["kind"] == "official_observation"
            and url.hostname == "api.vedur.is"
            and url.path.startswith("/weather/observations/")
            and self.db.execute(
                "SELECT 1 FROM requests WHERE job_id=? AND url=? AND status=200 "
                "AND finished IS NOT NULL AND error IS NULL AND parser_error IS NULL "
                "AND provider_status IS NULL AND truncated=0 ORDER BY id DESC LIMIT 1",
                (job["id"], job["url"]),
            ).fetchone()
            is not None
        )

    def restore_official_routes(self):
        """Release old six-hour holds caused by a 404 on a proven route once."""
        policy = "official_observation_route_404_v1"
        if self.db.execute("SELECT 1 FROM meta WHERE key=?", (policy,)).fetchone():
            return
        now = time.time()
        affected = []
        for row in self.db.execute(
            "SELECT * FROM jobs WHERE next_due>? AND "
            "json_extract(definition,'$.kind')='official_observation' ORDER BY next_due,id",
            (now,),
        ).fetchall():
            job = json.loads(row["definition"])
            latest = self.db.execute(
                "SELECT * FROM requests WHERE job_id=? AND finished IS NOT NULL "
                "ORDER BY id DESC LIMIT 1",
                (row["id"],),
            ).fetchone()
            if latest is None or not self.unexpected_official_404(job, latest):
                continue
            finished = latest["finished"]
            if row["next_due"] < finished + 21600:
                continue
            headers = json.loads(latest["headers"] or "{}")
            due = max(
                now + len(affected) * self.config["minimum_request_gap_seconds"],
                finished
                + max(
                    failure_delay(row["failures"]),
                    retry_after(headers.get("retry-after"), finished),
                ),
            )
            if due >= row["next_due"]:
                continue
            self.db.execute("UPDATE jobs SET next_due=? WHERE id=?", (due, row["id"]))
            affected.append(
                {
                    "job_id": row["id"],
                    "last_request_id": latest["id"],
                    "previous_next_due": row["next_due"],
                    "restored_next_due": due,
                }
            )
        self.db.execute("INSERT INTO meta VALUES (?,?)", (policy, str(now)))
        self.event(
            "official_observation_sampling_policy",
            {"policy": policy, "affected_jobs": affected},
        )

    def close(self):
        self.db.close()
        self.lock.close()

    def check_space(self):
        blobs = self.db.execute(
            "SELECT COALESCE(SUM(stored_bytes),0) FROM blobs"
        ).fetchone()[0]
        database = sum(p.stat().st_size for p in self.directory.glob("index.sqlite3*"))
        if blobs + database >= self.config["maximum_archive_bytes"]:
            raise RuntimeError("Archive size limit reached; existing data retained")
        if shutil.disk_usage(self.directory).free < self.config["minimum_free_bytes"]:
            raise RuntimeError("Free-space floor reached; existing data retained")

    def store_blob(self, body):
        digest = hashlib.sha256(body).hexdigest()
        if not self.db.execute(
            "SELECT 1 FROM blobs WHERE sha256=?", (digest,)
        ).fetchone():
            relative = Path("responses") / digest[:2] / (digest + ".bin.gz")
            path = self.directory / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            compressed = gzip.compress(body, mtime=0)
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(compressed)
            temporary.replace(path)
            self.db.execute(
                "INSERT INTO blobs VALUES (?,?,?,?)",
                (digest, str(relative), len(body), len(compressed)),
            )
        return digest

    def record(self, request_id, job, result):
        result["request_id"] = request_id
        digest = self.store_blob(result["body"])
        parser_error = None
        result["provider_status"] = None
        result["provider_error"] = None
        samples = []
        if successful_status(job, result["status"]) and not result["error"]:
            try:
                body = parse_body(result, self.config["maximum_response_bytes"])
                if job["kind"].startswith("cap_"):
                    self.db.execute("SAVEPOINT cap_record")
                    try:
                        cap.record_response(
                            self, request_id, job, body, result["status"]
                        )
                    except Exception:
                        self.db.execute("ROLLBACK TO cap_record")
                        raise
                    finally:
                        self.db.execute("RELEASE cap_record")
                elif job["kind"] == "website_build":
                    website_data.record_build(self, body, request_id)
                else:
                    samples = extract(job, body)
            except ProviderError as error:
                result["provider_status"] = error.status
                result["provider_error"] = str(error)
            except Exception as error:
                parser_error = f"{type(error).__name__}: {error}"
        self.db.execute(
            """UPDATE requests SET started=?,finished=?,elapsed=?,url=?,final_url=?,status=?,headers=?,blob_sha256=?,body_bytes=?,error=?,parser_error=?,truncated=? WHERE id=?""",
            (
                result["started"],
                result["finished"],
                result["elapsed"],
                result["url"],
                result["final_url"],
                result["status"],
                json.dumps(result["headers"]),
                digest,
                len(result["body"]),
                result["error"],
                parser_error,
                result["truncated"],
                request_id,
            ),
        )
        for sid, raw_time, normalized, details in samples:
            self.db.execute(
                "INSERT INTO samples(request_id,station_id,time_raw,time_utc,summary) VALUES (?,?,?,?,?)",
                (
                    request_id,
                    sid,
                    None if raw_time is None else str(raw_time),
                    normalized,
                    json.dumps(details, ensure_ascii=False),
                ),
            )
        self.db.execute(
            "UPDATE requests SET provider_status=?,provider_error=? WHERE id=?",
            (result["provider_status"], result["provider_error"], request_id),
        )
        self.db.commit()
        return parser_error

    def reschedule(self, row, job, result, parser_error):
        now = result["finished"]
        host = urlsplit(job["url"]).hostname
        host_row = self.db.execute(
            "SELECT * FROM hosts WHERE host=?", (host,)
        ).fetchone()
        status = result.get("provider_status") or result["status"]
        no_data = missing_observation(job, result) and not parser_error
        route_404 = self.unexpected_official_404(job, result)
        failed = not successful_status(job, status) or result["error"] or parser_error
        failures = row["failures"] + 1 if failed else 0
        factor = host_row["factor"]
        pause = 0
        host_failure = (
            status in {403, 429}
            or (status is not None and status >= 500)
            or result["error"]
        )
        if host_failure:
            count = host_row["failures"] + 1
            pause = max(
                retry_after(result["headers"].get("retry-after"), now),
                min(3600, 60 * 2 ** min(count - 1, 6)),
            )
            if status == 429:
                factor = min(16, factor * 2)
                pause = max(pause, 900)
            if status == 403:
                pause = max(pause, 86400)
            self.db.execute(
                "UPDATE hosts SET blocked_until=?,failures=?,factor=? WHERE host=?",
                (now + pause, count, factor, host),
            )
            self.event(
                "host_backoff",
                {
                    "host": host,
                    "seconds": pause,
                    "status": status,
                    "interval_multiplier": factor,
                },
            )
        elif successful_status(job, status) and not result["error"]:
            self.db.execute("UPDATE hosts SET failures=0 WHERE host=?", (host,))
        due = next_slot(row["next_due"], job["interval"] * factor, now)
        if no_data:
            due = max(due, now + retry_after(result["headers"].get("retry-after"), now))
        elif route_404:
            due = max(
                due,
                now + failure_delay(failures),
                now + retry_after(result["headers"].get("retry-after"), now),
            )
            self.event(
                "official_observation_route_404",
                {
                    "job_id": row["id"],
                    "request_id": result.get("request_id"),
                    "next_due": due,
                },
            )
        elif (
            status is not None
            and 400 <= status < 500
            and status not in {403, 408, 429}
            and not (status == 404 and job["kind"] in website_data.PAGE_KINDS)
        ):
            due = max(due, now + 21600)
        elif failed:
            due = max(due, now + failure_delay(failures))
        if job.get("once") and not failed:
            due = (
                float(
                    self.db.execute(
                        "SELECT value FROM meta WHERE key='stop_at'"
                    ).fetchone()[0]
                )
                + 1
            )
        if "utc_minute" in job:
            due = rain_timing.utc_slot(job, due)
        if no_data:
            self.event(
                "observation_missing",
                {
                    "job_id": job["id"],
                    "request_id": result.get("request_id"),
                    "next_due": due,
                    "interval_seconds": job["interval"] * factor,
                },
            )
        self.db.execute(
            "UPDATE jobs SET next_due=?,failures=? WHERE id=?",
            (due, failures, row["id"]),
        )
        self.db.commit()

    def run(self, max_requests=None):
        stop_at = float(
            self.db.execute("SELECT value FROM meta WHERE key='stop_at'").fetchone()[0]
        )
        completed = 0
        last_finish = 0.0
        last_heartbeat = 0.0
        while not STOP and time.time() < stop_at:
            now = time.time()
            if now - last_heartbeat >= 60:
                self.check_space()
                self.db.execute(
                    "INSERT OR REPLACE INTO meta VALUES ('heartbeat',?)", (str(now),)
                )
                self.db.commit()
                last_heartbeat = now
            rows = self.db.execute(
                "SELECT * FROM jobs WHERE next_due<=? ORDER BY next_due,id", (now,)
            ).fetchall()
            ready = None
            for row in rows:
                job = json.loads(row["definition"])
                host = self.db.execute(
                    "SELECT blocked_until,factor FROM hosts WHERE host=?",
                    (urlsplit(job["url"]).hostname,),
                ).fetchone()
                if host["blocked_until"] > now:
                    continue
                if (
                    "utc_minute" in job
                    and now - row["next_due"] > rain_timing.SLOT_TOLERANCE
                ):
                    due = next_slot(
                        row["next_due"],
                        job["interval"] * host["factor"],
                        now - rain_timing.SLOT_TOLERANCE,
                    )
                    with self.db:
                        self.db.execute(
                            "UPDATE jobs SET next_due=? WHERE id=?", (due, row["id"])
                        )
                        self.event(
                            "rain_timing_slot_missed",
                            {
                                "job_id": row["id"],
                                "scheduled_at": row["next_due"],
                                "next_due": due,
                            },
                        )
                    continue
                if job["kind"] in website_data.PAGE_KINDS:
                    job = website_data.resolve_job(self, job)
                    if job is None:
                        continue
                ready = (row, job)
                break
            if (
                ready is None
                or time.monotonic() - last_finish
                < self.config["minimum_request_gap_seconds"]
            ):
                time.sleep(0.5)
                continue
            row, job = ready
            scheduled_at = row["next_due"] if "utc_minute" in job else None
            with self.db:
                cursor = self.db.execute(
                    "INSERT INTO requests(job_id,scheduled_at,started,url) VALUES (?,?,?,?)",
                    (
                        job["id"],
                        row["next_due"],
                        now,
                        request_url(job, now if scheduled_at is None else scheduled_at),
                    ),
                )
            result = download(job, self.config, scheduled_at=scheduled_at)
            parser_error = self.record(cursor.lastrowid, job, result)
            self.reschedule(row, job, result, parser_error)
            last_finish = time.monotonic()
            completed += 1
            LOG.info(
                "%s status=%s bytes=%s elapsed=%.2fs error=%s parser=%s provider=%s",
                job["id"],
                result["status"],
                len(result["body"]),
                result["elapsed"],
                result["error"],
                parser_error,
                result.get("provider_status"),
            )
            if max_requests is not None and completed >= max_requests:
                break
        self.event(
            "stop",
            {
                "reason": "signal"
                if STOP
                else "campaign_completed"
                if time.time() >= stop_at
                else "request_limit"
            },
        )
        self.db.commit()


def successful_status(job, status):
    return status == 200 or (status == 204 and job["kind"] in cap.LIST_KINDS)


def load_config(path):
    config = json.loads(Path(path).read_text())
    if config.get("schema_version") != 1 or not 1 <= config["duration_days"] <= 30:
        raise ValueError("Unsupported campaign configuration")
    if not config["jobs"] or len({job["id"] for job in config["jobs"]}) != len(
        config["jobs"]
    ):
        raise ValueError("Missing or duplicate jobs")
    if (
        config["minimum_request_gap_seconds"] < 1
        or config["maximum_response_bytes"] > 16 * 1024 * 1024
    ):
        raise ValueError("Unsafe request limits")
    for job in config["jobs"]:
        if not valid_url(job["url"]) or job["interval"] < 60:
            raise ValueError("Unsupported URL or polling interval: " + job["id"])
    return config


def handle_stop(*_):
    global STOP
    STOP = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--cap-plan", help="Frozen additive CAP campaign plan")
    parser.add_argument(
        "--rain-timing",
        action="store_true",
        help="Enable the additive rain timing study",
    )
    parser.add_argument(
        "--rain-coverage",
        action="store_true",
        help="Collect rain evidence at all campaign locations",
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)
    archive = None
    try:
        archive = Archive(args.data_dir, load_config(args.config))
        if args.cap_plan:
            cap.install(archive, json.loads(Path(args.cap_plan).read_text()))
        if args.rain_timing or args.rain_coverage:
            rain_timing.install(archive)
        if args.rain_coverage:
            rain_timing.install_coverage(archive)
        archive.run(args.max_requests)
    except (ValueError, RuntimeError) as error:
        LOG.error("Collection stopped: %s", error)
        return 78
    finally:
        if archive is not None:
            archive.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
