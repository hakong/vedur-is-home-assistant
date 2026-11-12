"""Build readable catalogue and contract tables from the offline evidence profiles."""

import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import sqlite3
import xml.etree.ElementTree as ET

from .analyze import CORE, dump, write_csv


def classify(directory, archive):
    metadata = json.loads((directory / "metadata.json").read_text())
    manifest = json.loads((directory / "manifest.json").read_text())
    stations = json.loads((directory / "station-products.json").read_text())
    fields = json.loads((directory / "fields.json").read_text())
    endpoints = json.loads((directory / "endpoints.json").read_text())
    seed = json.loads(manifest["collector_meta"]["config"])["stations"]

    def latest(key):
        return metadata[key][-1]["payload"]

    catalogue = {str(row["station"]): row for row in latest("metadata_/stations")}
    active = {str(row["station"]) for row in latest("metadata_/stations?active=true")}
    maps = {}
    for kind in ("observation", "forecast"):
        maps[kind] = {
            str(row["properties"]["station"]["id"]): row
            for row in latest("gott_map_" + kind)["features"]
        }
    unit_rows = []
    for key, versions in metadata.items():
        if key.startswith("parameters_en"):
            for field, description in versions[-1]["payload"].items():
                unit_rows.append(
                    dict(
                        product=key.removeprefix("parameters_en"),
                        field=field,
                        provider_description=description,
                        evidence_request=versions[-1]["request"],
                    )
                )
    write_csv(directory / "parameter-definitions.csv", unit_rows)
    sf = {(row["product"], row["station"]): row for row in stations}
    ff = defaultdict(dict)
    for row in fields:
        ff[(row["product"], row["station"])][row["field"]] = row
    names = {}
    table = []
    for selected in seed:
        sid = str(selected["station_id"])
        info = catalogue.get(sid, {})
        map_station = next(
            (
                maps[k][sid]["properties"]["station"]
                for k in ("observation", "forecast")
                if sid in maps[k]
            ),
            {},
        )
        name = info.get("name") or map_station.get("name") or selected.get("name")
        names[sid] = name
        row = dict(
            station_id=sid,
            name=name,
            owner=info.get("owner") or selected.get("owner"),
            type=info.get("type", selected.get("type")),
            official_active=sid in active,
            gott_observation_map=sid in maps["observation"],
            gott_forecast_map=sid in maps["forecast"],
        )
        for product in (
            "official_10min",
            "gott_latest",
            "xml_obs_en",
            "gott_chart_nextDays",
            "xml_forec_en",
        ):
            prof = sf.get((product, sid), {})
            row[product + "_timestamps"] = prof.get("distinct_timestamps", 0)
            row[product + "_median_step_minutes"] = prof.get(
                "time_step_minutes", {}
            ).get("median")
            row[product + "_age_at_cutoff_minutes"] = (
                prof.get("source_age_at_cutoff_minutes")
                if product in {"official_10min", "gott_latest", "xml_obs_en"}
                else None
            )
            available = []
            for key, aliases in CORE.items():
                if any(
                    ff.get((product, sid), {})
                    .get(alias, {})
                    .get("states", {})
                    .get("present", 0)
                    for alias in aliases
                ):
                    available.append(key)
            row[product + "_observed_fields"] = available
        table.append(row)
    write_csv(directory / "selected-stations.csv", table)
    dump(directory / "selected-stations.json", table)
    cat_rows = []
    for sid in sorted(
        set(catalogue) | set(maps["observation"]) | set(maps["forecast"]), key=int
    ):
        info = catalogue.get(sid, {})
        m = next(
            (
                maps[k][sid]["properties"]["station"]
                for k in ("observation", "forecast")
                if sid in maps[k]
            ),
            {},
        )
        cat_rows.append(
            dict(
                station_id=sid,
                name=info.get("name", m.get("name")),
                gott_name=m.get("name"),
                owner=info.get("owner"),
                type=info.get("type"),
                official_active=sid in active,
                gott_observation_map=sid in maps["observation"],
                gott_forecast_map=sid in maps["forecast"],
                selected=sid in names,
            )
        )
    write_csv(directory / "catalogue.csv", cat_rows)
    schema = latest("metadata_/openapi.json")
    cap_schema = latest("cap_schema")
    inventory = []
    for api, spec in (("weather", schema), ("cap", cap_schema)):
        for path, methods in spec["paths"].items():
            for method, definition in methods.items():
                if method.lower() not in {"get", "post", "put", "delete", "patch"}:
                    continue
                inventory.append(
                    dict(
                        api=api,
                        path=path,
                        method=method,
                        summary=definition.get("summary"),
                        tags=definition.get("tags"),
                        scope="EDR/WIGOS alternate access; not polled"
                        if path.startswith("/rodeo")
                        else "See endpoints.csv for actual calls; schema presence alone is not empirical validation",
                    )
                )
    write_csv(directory / "documented-endpoints.csv", inventory)
    codes = []
    for product in sorted({f["product"] for f in fields}):
        for field in ("W", "icon", "model", "w_txt_en", "d_txt", "D", "cl_status"):
            values = Counter()
            for row in fields:
                if row["product"] == product and row["field"] == field:
                    values.update(row["strings"])
            if values:
                codes.append(dict(product=product, field=field, values=dict(values)))
    dump(directory / "observed-codes.json", codes)
    write_csv(directory / "observed-codes.csv", codes)
    snapshot = Path(manifest["snapshot"]).resolve()
    db = sqlite3.connect(f"{snapshot.as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    evidence = []
    targets = {
        88575,
        88622,
        88725,
        88739,
        89482,
        125479,
        125572,
        125717,
        125763,
        125764,
        125767,
        125795,
        125797,
        125859,
    }
    # Capture one native visibility/cloud observation with the matching SYNOP.
    for r in db.execute(
        "SELECT r.id,s.summary FROM requests r JOIN samples s ON s.request_id=r.id WHERE r.job_id=? ORDER BY r.id",
        ("gott_latest_1",),
    ):
        record = json.loads(r["summary"]).get("record", {})
        if record.get("visibility") is not None:
            targets.add(r["id"])
            stamp = record["observationTime"]
            match = db.execute(
                "SELECT r.id FROM requests r JOIN samples s ON s.request_id=r.id WHERE r.job_id=? AND s.station_id=? AND s.time_raw=? LIMIT 1",
                ("official_synop", "1", stamp),
            ).fetchone()
            if match:
                targets.add(match[0])
            break
    for request_id in sorted(targets):
        row = db.execute(
            "SELECT r.*,b.path FROM requests r JOIN blobs b ON b.sha256=r.blob_sha256 WHERE r.id=?",
            (request_id,),
        ).fetchone()
        body = gzip.decompress((archive / row["path"]).read_bytes())
        if body.lstrip().startswith(b"<"):
            payload = [
                dict(
                    station=v.get("id"),
                    valid=v.get("valid"),
                    **{child.tag: child.text for child in v},
                )
                for v in ET.fromstring(body).findall("station")
            ]
        else:
            payload = json.loads(body)
        keep = {
            "stationId",
            "lastObservationTime",
            "valid",
            "err",
            "T",
            "F",
            "FG",
            "R",
            "station",
            "name",
            "time",
            "observationTime",
            "year",
            "month",
            "day",
            "hour",
            "t",
            "rh",
            "r",
            "r_raw",
            "f",
            "fg",
            "d",
            "p",
            "ps",
            "count_measurements",
            "created_time",
            "temperature",
            "humidity",
            "windSpeed",
            "maxWindGust",
            "windDirection",
            "precipitation",
            "pressure",
            "visibility",
            "v",
            "v_txt_en",
            "n",
            "n_txt_en",
            "cloudCover",
            "isManned",
            "highestTemperature",
            "lowestTemperature",
        }
        selected = (
            [
                v
                for v in payload
                if str(v.get("station", v.get("stationId")))
                in {"1474", "34326", "1", "31475", "2693", "31109", "26400"}
            ]
            if isinstance(payload, list)
            else [payload]
        )
        evidence.append(
            dict(
                request=request_id,
                url=row["url"],
                fetched_epoch=row["finished"],
                body_sha256=row["blob_sha256"],
                records=[
                    {k: v for k, v in rec.items() if k in keep} for rec in selected
                ],
            )
        )
    dump(directory / "evidence-examples.json", evidence)
    cap = {}
    for key, q in {
        "types_status": "SELECT json_extract(c.record,'$.status') status,json_extract(c.record,'$.msgType') type,COUNT(*) n FROM cap_records c JOIN requests r ON r.id=c.request_id JOIN jobs j ON j.id=r.job_id WHERE json_extract(j.definition,'$.kind')='cap_json' GROUP BY 1,2",
        "sent_range": "SELECT MIN(sent) oldest,MAX(sent) newest FROM cap_records",
        "active_status": "SELECT r.status,COUNT(*) n FROM requests r WHERE job_id='cap_active' GROUP BY status",
        "history_status": "SELECT r.status,COUNT(*) n FROM requests r WHERE job_id='cap_recent' GROUP BY status",
        "errors": "SELECT r.status,r.error,r.parser_error,COUNT(*) n FROM requests r JOIN jobs j ON j.id=r.job_id WHERE json_extract(j.definition,'$.source')='cap' AND (r.status NOT IN (200,204) OR r.error IS NOT NULL OR r.parser_error IS NOT NULL) GROUP BY 1,2,3",
    }.items():
        cap[key] = [dict(r) for r in db.execute(q)]
    dump(directory / "cap-profile.json", cap)
    summary = dict(
        official_catalogue=len(catalogue),
        official_active=len(active),
        gott_observation_map=len(maps["observation"]),
        gott_forecast_map=len(maps["forecast"]),
        catalogue_union=len(cat_rows),
        selected=len(table),
        documented_paths_weather=len(schema["paths"]),
        documented_paths_cap=len(cap_schema["paths"]),
        parameter_definitions=len(unit_rows),
        parsed_endpoint_jobs=len(endpoints),
    )
    dump(directory / "classification-summary.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    args = parser.parse_args()
    classify(args.directory, args.archive)
