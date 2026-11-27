"""Set up or record only the separate Vedur installation via the HA API."""

import argparse
import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .parallel_release import DOMAIN, LEGACY

STATIONS = {
    "temperature": (1474, 31475, 1470, 3471, 4380),
    "rain": (1474, 3471, 4380),
    "forecast": (1474, 31475),
}
ENTRIES = "/api/config/config_entries/entry"
FLOW = "/api/config/config_entries/flow"
FIELDS = {
    "temperature": "t",
    "dew_point": "td",
    "humidity": "rh",
    "wind_speed": "f",
    "wind_gust": "fg",
    "wind_direction": "d",
    "sea_level_pressure": "p",
    "station_pressure": "ps",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class RequestError(RuntimeError):
    pass


class HomeAssistant:
    def __init__(self):
        url = urlsplit(os.environ["HA_URL"])
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("Expected a direct HTTPS Home Assistant address")
        self.base = f"{url.scheme}://{url.netloc}"
        self.client = self.base + "/"
        self.opener = build_opener(NoRedirect)
        self.access = self.refresh = None

    def request(self, path, data=None, *, form=False, timeout=30):
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("Expected a local API path")
        headers = {"Accept": "application/json"}
        if self.access is not None and path.startswith("/api/"):
            headers["Authorization"] = f"Bearer {self.access}"
        payload = None
        if data is not None:
            headers["Content-Type"] = (
                "application/x-www-form-urlencoded" if form else "application/json"
            )
            payload = (urlencode(data) if form else json.dumps(data)).encode()
        request = Request(self.base + path, data=payload, headers=headers)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                body = response.read()
        except HTTPError as err:
            # Auth flow bodies can contain codes or sensitive account data.
            raise RequestError(f"{path.split('?')[0]}: HTTP {err.code}") from None
        except (URLError, TimeoutError, OSError):
            raise RequestError(f"{path.split('?')[0]}: connection failed") from None
        try:
            return json.loads(body) if body else None
        except ValueError:
            raise RequestError(f"{path.split('?')[0]}: expected JSON") from None

    def __enter__(self):
        flow = self.request(
            "/auth/login_flow",
            {
                "client_id": self.client,
                "redirect_uri": self.client,
                "handler": ["homeassistant", None],
                "type": "authorize",
            },
        )
        result = self.request(
            f"/auth/login_flow/{flow['flow_id']}",
            {
                "client_id": self.client,
                "username": os.environ["HA_USER"],
                "password": os.environ["HA_PASS"],
            },
        )
        if result.get("type") != "create_entry" or not isinstance(
            result.get("result"), str
        ):
            raise RequestError("Login did not complete; check credentials or MFA")
        tokens = self.request(
            "/auth/token",
            {
                "grant_type": "authorization_code",
                "client_id": self.client,
                "code": result["result"],
            },
            form=True,
        )
        self.access, self.refresh = tokens["access_token"], tokens["refresh_token"]
        return self

    def __exit__(self, *_args):
        try:
            self.request(
                "/auth/token", {"action": "revoke", "token": self.refresh}, form=True
            )
        except RequestError:
            print("Could not revoke the current session after disconnect", flush=True)

    def entries(self, domain):
        return self.request(f"{ENTRIES}?{urlencode({'domain': domain})}")

    def add(self, kind, station):
        flow = self.request(FLOW, {"handler": DOMAIN})
        if flow["type"] != "menu" or kind not in flow["menu_options"]:
            raise RequestError(f"Unexpected flow for {DOMAIN}")
        path = f"{FLOW}/{flow['flow_id']}"
        form = self.request(path, {"next_step_id": kind})
        if form["type"] != "form" or form["step_id"] != kind:
            raise RequestError(f"Unexpected station form for {kind}")
        result = self.request(path, {"station_id": str(station)})
        if result["type"] == "abort" and result.get("reason") == "already_configured":
            return False
        if result["type"] != "create_entry":
            raise RequestError(
                f"Could not add {kind} station {station}: {result['type']}"
            )
        return True


def print_status(ha):
    print("HA version:", ha.request("/api/config")["version"], flush=True)
    for domain in (LEGACY, DOMAIN):
        entries = ha.entries(domain)
        print(domain, [item["state"] for item in entries], flush=True)
    handlers = ha.request("/api/config/config_entries/flow_handlers")
    print("Parallel configuration available:", DOMAIN in handlers, flush=True)


def setup(ha):
    for kind, stations in STATIONS.items():
        for station in stations:
            added = ha.add(kind, station)
            print(
                f"{'Configured' if added else 'Already configured'} {kind}: {station}",
                flush=True,
            )
            time.sleep(1)
    print_status(ha)


def inventory(config, before, started, output):
    """Verify the original installation and record only selected fixed sensors."""
    saved = json.loads(before.read_text())
    legacy = config / "custom_components" / LEGACY
    actual = {
        str(path.relative_to(legacy)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in legacy.rglob("*")
        if path.is_file() and path.suffix != ".pyc"
    }
    entries = json.loads((config / ".storage/core.config_entries").read_text())["data"][
        "entries"
    ]
    if actual != saved["component_sha256"] or {
        item["entry_id"] for item in entries if item["domain"] == LEGACY
    } != set(saved["legacy_entry_ids"]):
        raise RuntimeError("Legacy component files or entries differ from before")
    count = sum(item["domain"] == DOMAIN for item in entries)
    if count != sum(map(len, STATIONS.values())):
        raise RuntimeError(f"Expected all parallel entries to be saved, found {count}")
    registry = json.loads((config / ".storage/core.entity_registry").read_text())[
        "data"
    ]["entities"]
    entities = []
    for item in registry:
        info = classify_entity(item)
        if info is not None:
            entities.append(info)
    kinds = {
        kind: sum(e["kind"] == kind for e in entities)
        for kind in ("observation", "rain", "rain_status", "forecast_status", "legacy")
    }
    if any(
        kinds[kind] != expected
        for kind, expected in (
            ("observation", len(STATIONS["temperature"]) * len(FIELDS)),
            ("rain", len(STATIONS["rain"])),
            ("rain_status", len(STATIONS["rain"])),
            ("forecast_status", len(STATIONS["forecast"])),
        )
    ):
        raise RuntimeError(f"Unexpected recorder entity counts: {kinds}")
    trial = {
        "started_utc": started.isoformat(),
        "ends_utc": (started + timedelta(days=5)).isoformat(),
        "entities": entities,
    }
    with output.open("x") as handle:
        json.dump(trial, handle, indent=2)
    print("Verified original files and config entries; tracking", kinds, flush=True)
    print("Trial:", trial["started_utc"], "to", trial["ends_utc"], flush=True)


def classify_entity(item):
    if item["disabled_by"] is not None or not item["entity_id"].startswith("sensor."):
        return None
    platform, key = item["platform"], item["unique_id"]
    if platform == DOMAIN:
        if match := re.fullmatch(r"pilot_(\d+)_official_aws_10min_(\w+)", key):
            sid, field = int(match[1]), FIELDS.get(match[2])
            if sid not in STATIONS["temperature"] or field is None:
                return None
            kind = "observation"
        elif match := re.fullmatch(
            r"rain_(\d+)_(hourly_precipitation|rain_status)", key
        ):
            sid, field = int(match[1]), "precipitation"
            if sid not in STATIONS["rain"]:
                return None
            kind = "rain" if match[2] == "hourly_precipitation" else "rain_status"
        elif match := re.fullmatch(r"(\d+)_gottvedur_highchart_status", key):
            sid, field, kind = int(match[1]), None, "forecast_status"
            if sid not in STATIONS["forecast"]:
                return None
        else:
            return None
    elif platform == LEGACY and (
        match := re.fullmatch(r"vedur_is_(1470|1474|31475)_(t|td|rh|f|fg|d|p)", key)
    ):
        sid, field, kind = int(match[1]), match[2], "legacy"
    else:
        return None
    return {
        "entity_id": item["entity_id"],
        "platform": platform,
        "kind": kind,
        "station_id": sid,
        "field": field,
    }


def record(ha, input_path, output, until):
    trial = json.loads(input_path.read_text())
    start = datetime.fromisoformat(trial["started_utc"])
    stop = min(until or datetime.fromisoformat(trial["ends_utc"]), datetime.now(UTC))
    if not start < stop:
        raise ValueError("Expected a completed part of the trial")
    entity_ids = [item["entity_id"] for item in trial["entities"]]
    if not all(item["platform"] in {LEGACY, DOMAIN} for item in trial["entities"]):
        raise ValueError("Refusing to export entities outside the two Vedur domains")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    while start < stop:
        end = min(start + timedelta(days=1), stop)
        result = []
        for offset in range(0, len(entity_ids), 24):
            params = urlencode(
                {
                    "filter_entity_id": ",".join(entity_ids[offset : offset + 24]),
                    "end_time": end.isoformat(),
                    "significant_changes_only": 0,
                    "skip_initial_state": 1,
                }
            )
            path = f"/api/history/period/{quote(start.isoformat(), safe='')}?{params}"
            result.extend(ha.request(path, timeout=90))
        filename = output / f"{start.strftime('%Y%m%dT%H%M%SZ')}.json"
        filename.write_text(json.dumps(result, separators=(",", ":")) + "\n")
        print(
            "Recorder:",
            start.isoformat(),
            end.isoformat(),
            sum(map(len, result)),
            flush=True,
        )
        start = end


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("status", "restart", "setup", "record", "inventory")
    )
    parser.add_argument("--trial", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--until", type=datetime.fromisoformat)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--started", type=datetime.fromisoformat)
    args = parser.parse_args()
    if args.action == "inventory":
        if not all((args.config, args.before, args.started, args.output)):
            parser.error(
                "inventory requires --config, --before, --started and --output"
            )
        inventory(args.config, args.before, args.started, args.output)
        return
    if args.action == "record" and (not args.trial or not args.output):
        parser.error("record requires --trial and --output")
    with HomeAssistant() as ha:
        if args.action == "status":
            print_status(ha)
        elif args.action == "setup":
            setup(ha)
        elif args.action == "record":
            record(ha, args.trial, args.output, args.until)
        else:
            result = ha.request("/api/config/core/check_config", {})
            if result["result"] != "valid":
                raise RequestError(
                    "Production configuration check failed; not restarting"
                )
            print("Production configuration valid; requesting restart", flush=True)
            try:
                ha.request("/api/services/homeassistant/restart", {})
            except RequestError:
                print(
                    "Restart request disconnected; checking HA instead of retrying it",
                    flush=True,
                )
            for _ in range(25):
                time.sleep(5)
                try:
                    if DOMAIN in ha.request(
                        "/api/config/config_entries/flow_handlers", timeout=5
                    ):
                        print_status(ha)
                        break
                except RequestError:
                    continue
            else:
                raise RequestError(
                    "HA did not advertise the parallel integration after restart"
                )


if __name__ == "__main__":
    main()
