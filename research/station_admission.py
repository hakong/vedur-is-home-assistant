"""Bounded individual/basic versus batch/all probe; never changes admission itself."""

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CANDIDATES = (1470, 3471, 4380, 5960)
BASE = "https://api.vedur.is/weather"
FIELDS = ("time", "t", "rh", "td", "f", "fg", "d", "d_txt", "p", "ps")


def fetch(path, params=()):
    url = BASE + path + ("?" + urlencode(params) if params else "")
    request = Request(url, headers={"User-Agent": "Vedur-rewrite-research/0.1"})
    started = datetime.now(UTC).isoformat()
    try:
        response = urlopen(request, timeout=20)
    except HTTPError as err:
        response = err
    with response:
        body = response.read(2 * 1024 * 1024 + 1)
        if len(body) > 2 * 1024 * 1024:
            raise ValueError("response_too_large")
        record = {
            "url": url,
            "started_utc": started,
            "received_utc": datetime.now(UTC).isoformat(),
            "http_status": response.status,
            "body_sha256": hashlib.sha256(body).hexdigest(),
            "body": body.decode("utf-8"),
        }
    time.sleep(2)
    return record


def row_for(record, station):
    if record["http_status"] != 200:
        raise ValueError("http_error")
    payload = json.loads(record["body"])
    if not isinstance(payload, list) or any(
        not isinstance(row, dict) or type(row.get("station")) is not int
        for row in payload
    ):
        raise ValueError("invalid_envelope")
    rows = [row for row in payload if row["station"] == station]
    if len(rows) != 1:
        raise ValueError("missing_or_duplicate_station")
    return rows[0]


def same_fields(first, second):
    # Missing and null are distinct; booleans cannot pass as numeric equality.
    return all(
        (key in first) == (key in second)
        and type(first.get(key)) is type(second.get(key))
        and first.get(key) == second.get(key)
        for key in FIELDS
    )


def assess(capture, catalogue):
    results = {}
    for sid in capture["station_ids"]:
        metadata = capture["metadata"][str(sid)]
        if metadata["http_status"] != 200:
            raise ValueError("metadata_http_error")
        row = json.loads(metadata["body"])
        expected = catalogue[sid]
        identity = (
            type(row.get("station")) is int
            and row["station"] == sid
            and row.get("type") == expected["type"] == "sj"
            and row.get("name") == expected["name"]
            and row.get("owner") == expected["owner"]
            and row.get("lat") == expected["latitude"]
            and row.get("lon") == expected["longitude"]
        )
        individual = row_for(capture["individual"][str(sid)], sid)
        matches = [
            label
            for label in ("before", "after")
            if same_fields(individual, row_for(capture[label], sid))
        ]
        results[str(sid)] = {"metadata_matches": identity, "matching_batches": matches}
    return results


def archived_examples(snapshot, archive):
    """Keep original station rows from the first batch, not shifted test weather."""
    import sqlite3
    from contextlib import closing

    from .audit import read_response
    from .moisture_study import excerpt

    with closing(
        sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        request = db.execute(
            "SELECT r.*,b.path,b.raw_bytes FROM requests r JOIN blobs b "
            "ON b.sha256=r.blob_sha256 WHERE r.job_id='official_10min' "
            "AND r.status=200 ORDER BY r.finished,r.id LIMIT 1"
        ).fetchone()
        return [
            excerpt(request, row, FIELDS[1:])
            for row in json.loads(read_response(request, archive))
            if row["station"] in CANDIDATES
        ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--from-capture", type=Path)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if args.from_capture:
        if not args.snapshot or not args.archive:
            parser.error("Offline evidence export requires --snapshot and --archive")
        evidence = {
            "probe": json.loads(args.from_capture.read_text()),
            "archive": archived_examples(args.snapshot, args.archive),
        }
        args.output.write_text(
            json.dumps(evidence, indent=2, ensure_ascii=False) + "\n"
        )
        return
    catalogue = {
        s["station_id"]: s
        for s in json.loads(Path("research/stations.json").read_text())
    }
    capture = {"station_ids": list(CANDIDATES), "metadata": {}, "individual": {}}
    params = [("parameters", "all"), *(("station_id", sid) for sid in CANDIDATES)]
    try:
        capture["before"] = fetch("/observations/aws/10min/latest", params)
        if capture["before"]["http_status"] != 200:
            raise ValueError("batch_http_error; stop without retrying")
        for sid in CANDIDATES:
            capture["individual"][str(sid)] = fetch(
                "/observations/aws/10min/latest",
                [("parameters", "basic"), ("station_id", sid)],
            )
            if capture["individual"][str(sid)]["http_status"] != 200:
                raise ValueError("individual_http_error; stop without retrying")
        capture["after"] = fetch("/observations/aws/10min/latest", params)
        if capture["after"]["http_status"] != 200:
            raise ValueError("batch_http_error; stop without retrying")
        for sid in CANDIDATES:
            capture["metadata"][str(sid)] = fetch(f"/stations/{sid}")
            if capture["metadata"][str(sid)]["http_status"] != 200:
                raise ValueError("metadata_http_error; stop without retrying")
        capture["assessment"] = assess(capture, catalogue)
    finally:
        args.output.write_text(json.dumps(capture, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
