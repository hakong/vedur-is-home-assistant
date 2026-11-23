"""Discover the public website build used by its structured station pages."""

import json
import re
from html.parser import HTMLParser

PAGE_KINDS = {"website_observation_page", "website_forecast_page"}
BUILD_KEY = "website_build_id"


class NextData(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.in_data = False
        self.complete = False
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("id") == "__NEXT_DATA__":
            if self.complete:
                raise ValueError("Duplicate website build data")
            self.in_data = True

    def handle_data(self, data):
        if self.in_data:
            self.chunks.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.in_data:
            self.in_data = False
            self.complete = True


def build_id(body):
    parser = NextData()
    parser.feed(body.decode("utf-8"))
    parser.close()
    if not parser.complete:
        raise ValueError("Website build data missing from station page")
    data = json.loads("".join(parser.chunks))
    if not isinstance(data, dict) or data.get("page") != "/vedur/athuganir/[stationId]":
        raise ValueError("Unexpected website build discovery page")
    build = data.get("buildId")
    if not isinstance(build, str) or not re.fullmatch(r"[A-Za-z0-9_-]{6,128}", build):
        raise ValueError("Invalid website build ID")
    return build


def resolve_job(archive, job):
    cached = archive.db.execute(
        "SELECT value FROM meta WHERE key=?", (BUILD_KEY,)
    ).fetchone()
    if cached:
        return dict(job, url=job["url"].replace("{build_id}", cached[0]))
    return None


def record_build(archive, body, request_id):
    new = build_id(body)
    existing = archive.db.execute(
        "SELECT value FROM meta WHERE key=?", (BUILD_KEY,)
    ).fetchone()
    old = existing[0] if existing else None
    if new != old:
        archive.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (BUILD_KEY, new))
        archive.event(
            "website_build_changed", {"old": old, "new": new, "request_id": request_id}
        )
