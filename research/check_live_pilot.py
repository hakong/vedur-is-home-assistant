"""Check isolated HA logs against the responses used, not a later provider poll."""

import argparse
import base64
import json
import math
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .rain_comparison import epoch

FIELDS = {
    "t": "°C",
    "td": "°C",
    "rh": "%",
    "f": "m/s",
    "fg": "m/s",
    "p": "hPa",
    "ps": "hPa",
}


def rows(path):
    with path.open() as f:
        for line in f:
            # A check can run while the disposable pilot is still logging.
            if line.endswith("\n"):
                yield json.loads(line)


def num(value):
    return type(value) in (int, float) and math.isfinite(value)


def check(directory):
    raw_obs, raw_forecasts = defaultdict(list), defaultdict(list)
    http, counts, statuses, caps = Counter(), Counter(), Counter(), Counter()
    discrepancies = []
    first = last = None
    for event in rows(directory / "provider.jsonl"):
        url = urlsplit(event["url"])
        status = event.get("status", event.get("error", "unknown"))
        http[f"{url.hostname}:{status}"] += 1
        if status != 200 or not event["body_complete"]:
            continue
        query = parse_qs(url.query)
        receipt = epoch(event["finished_utc"])
        try:
            data = json.loads(
                base64.b64decode(event["decoded_body_b64"], validate=True)
            )
        except ValueError:
            counts["unparseable_provider_body"] += 1
            continue
        if url.path.endswith("/aws/10min/latest") and isinstance(data, list):
            station = int(query["station_id"][0])
            for row in data:
                if (
                    isinstance(row, dict)
                    and row.get("station") == station
                    and (stamp := epoch(row.get("time"))) is not None
                ):
                    raw_obs[station, stamp].append((receipt, row))
        elif (
            url.path.endswith("/highChart/")
            and isinstance(data, dict)
            and all(isinstance(data.get(key), list) for key in ("today", "nextDays"))
        ):
            station = int(query["stationId"][0])
            raw_forecasts[station].append(
                (
                    receipt,
                    {
                        epoch(point.get("time")): point
                        for point in data["today"] + data["nextDays"]
                        if isinstance(point, dict)
                    },
                )
            )

    def received_before(evidence, at):
        return next((r for stamp, r in reversed(evidence) if stamp <= at), None)

    def compare(label, entity, sample, **evidence):
        counts[label] += 1
        if len(discrepancies) < 30:
            discrepancies.append(
                {"kind": label, "entity_id": entity, "sample": sample, **evidence}
            )

    for sample in rows(directory / "home-assistant.jsonl"):
        if "states" not in sample:
            continue
        stamp = epoch(sample["recorded_utc"])
        first = first or sample["recorded_utc"]
        last = sample["recorded_utc"]
        counts["ha_samples"] += 1
        for entity, state in sample["states"].items():
            if state is None:
                continue
            attributes = state["attributes"]
            if entity.endswith("_feed_status"):
                caps[state["state"]] += 1
            if attributes.get("source_product") != "official_aws_10min":
                continue
            key, sid = attributes.get("source_field"), attributes.get("station_id")
            if key not in FIELDS or state["state"] in {
                "unavailable",
                "unknown",
                "current",
                "retained",
                "stale",
                "waiting",
                "error",
                "missing",
                "quality_rejected",
            }:
                continue
            try:
                value = float(state["state"])
            except (TypeError, ValueError):
                compare("invalid_observation_state", entity, last, shown=state["state"])
                continue
            status = attributes.get("data_status")
            statuses[status or "unknown"] += 1
            measured_at = epoch(attributes.get("observation_time"))
            expires_at = epoch(attributes.get("expires_at"))
            raw = received_before(
                raw_obs[sid, measured_at], epoch(state["last_updated"])
            )
            if not raw:
                compare(
                    "observation_unverified",
                    entity,
                    last,
                    station=sid,
                    observed=attributes.get("observation_time"),
                )
            elif (
                not num(raw.get(key))
                or not num(value)
                or abs(raw[key] - value) > 1e-6
                or attributes.get("unit_of_measurement") != FIELDS[key]
            ):
                compare(
                    "observation_mismatch",
                    entity,
                    last,
                    field=key,
                    raw=raw.get(key),
                    shown=value,
                    unit=attributes.get("unit_of_measurement"),
                )
            else:
                counts["observation_values_matched"] += 1
            if expires_at is None or stamp >= expires_at:
                compare(
                    "observation_past_expiry",
                    entity,
                    last,
                    expiry=attributes.get("expires_at"),
                )

        for entity, result in sample["forecasts"].items():
            forecast = result.get("forecast") or []
            forecast_state = sample["states"].get(entity)
            if result.get("service_error"):
                if forecast_state is None or forecast_state["state"] == "unavailable":
                    counts["unavailable_forecast_service"] += 1
                else:
                    compare(
                        "unexpected_forecast_service_error",
                        entity,
                        last,
                        error=result["service_error"],
                    )
            if not forecast:
                counts["empty_forecast_samples"] += 1
                continue
            attributes = forecast_state["attributes"] if forecast_state else {}
            sid = attributes.get("forecast_station_id")
            checked = epoch(attributes.get("last_successful_check"))
            raw_rows = (
                received_before(raw_forecasts[sid], checked)
                if checked is not None
                else None
            )
            if not raw_rows:
                compare("forecast_unverified", entity, last, station=sid)
                continue
            valid_times = [epoch(point.get("datetime")) for point in forecast]
            if None in valid_times:
                compare("invalid_forecast_timestamp", entity, last)
                continue
            if any(b - a != 3600 for a, b in pairwise(valid_times)):
                compare("nonhourly_forecast", entity, last)
            unit = attributes.get("wind_speed_unit")
            for valid, point in zip(valid_times, forecast, strict=True):
                raw = raw_rows.get(valid, {})
                for key, reading, factor, unit_ok in (
                    (
                        "temperature",
                        "temperature",
                        1,
                        attributes.get("temperature_unit") == "°C",
                    ),
                    (
                        "wind_speed",
                        "windSpeed",
                        3.6 if unit == "km/h" else 1,
                        unit in {"km/h", "m/s"},
                    ),
                    (
                        "precipitation",
                        "precipitation",
                        1,
                        attributes.get("precipitation_unit") == "mm",
                    ),
                ):
                    if key not in point:
                        continue
                    value = raw.get(reading)
                    verified_interval = key != "precipitation" or (
                        raw.get("model") == "ig"
                        and raw_rows.get(valid - 3600, {}).get("model") == "ig"
                    )
                    if (
                        not num(value)
                        or not num(point[key])
                        or abs(value * factor - point[key]) > 0.051
                        or not verified_interval
                        or not unit_ok
                    ):
                        compare(
                            "forecast_value_mismatch",
                            entity,
                            last,
                            field=key,
                            raw=value,
                            shown=point[key],
                            valid=point["datetime"],
                        )
                    else:
                        counts[f"forecast_{key}_matched"] += 1
    return {
        "first_sample": first,
        "last_sample": last,
        "http": dict(http),
        "counts": dict(counts),
        "observation_statuses": dict(statuses),
        "cap_feed_statuses": dict(caps),
        "first_discrepancies": discrepancies,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    args = cli.parse_args()
    print(json.dumps(check(args.directory), indent=2))


if __name__ == "__main__":
    main()
