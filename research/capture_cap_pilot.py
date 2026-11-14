"""Capture one public active CAP snapshot and one predecessor for pilot tests."""

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

BASE = "https://api.vedur.is/cap"


def fetch(path):
    url = BASE + path
    with urlopen(
        Request(url, headers={"User-Agent": "vedur-is-research/CAP-pilot"}), timeout=30
    ) as response:
        raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("Response too large")
        return {
            "url": url,
            "status": response.status,
            "received_utc": datetime.now(UTC).isoformat(),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "body": json.loads(raw),
        }


def path(item):
    return "/capbroker/sender/{}/identifier/{}/sent/{}/json".format(
        *(quote(item[key], safe="") for key in ("sender", "identifier", "sent"))
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    index = fetch("/capbroker/active/category/Met")
    if not isinstance(index["body"], list) or len(index["body"]) > 64:
        raise ValueError("Unexpected index")
    messages = []
    for item in index["body"]:
        time.sleep(0.25)
        messages.append(fetch(path(item)))
    predecessor = None
    for message in messages:
        refs = message["body"]["alert"].get("references")
        if isinstance(refs, str) and refs:
            parts = refs.split()[0].split(",")
            predecessor = fetch(
                path(dict(zip(("sender", "identifier", "sent"), parts, strict=True)))
            )
            break
    args.output.write_text(
        json.dumps(
            {
                "note": "Unmodified public JSON payloads; hashes refer to original HTTP bodies before JSON formatting. No private HA data.",
                "index": index,
                "messages": messages,
                "predecessor": predecessor,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
