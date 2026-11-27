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
    "d": "°",
    "p": "hPa",
    "ps": "hPa",
}
# Keep the replay independent of HA and the runtime parser. This is the
# expected icon projection for the reviewed product, not a text heuristic.
CONDITIONS = {
    icon: condition
    for condition, icons in {
        "sunny": "ClearSky",
        "clear-night": "ClearSkyNight",
        "partlycloudy": "PartlyCloudy PartlyCloudyNight",
        "cloudy": "Cloudy CloudyNight Overcast",
        "rainy": (
            "LightRain Rain RainShowers RainShowersNight LightRainShowers "
            "LightRainShowersNight LightDrizzle Drizzle FreezingRain"
        ),
        "snowy-rainy": "LightSleet Sleet SleetShowers SleetShowersNight",
        "snowy": "LightSnow Snow SnowShowers SnowShowersNight BlowingSnow",
        "windy": "Storm",
        "exceptional": "DustDevil DustStorm",
        "fog": "Fog FogDrizzle FogMist",
        "hail": "Hail HailNight",
        "lightning": "LightThunder Thunder",
    }.items()
    for icon in icons.split()
}


def rows(path):
    with path.open() as f:
        for line in f:
            # A check can run while the disposable pilot is still logging.
            if line.endswith("\n"):
                yield json.loads(line)


def num(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def expected_forecast(row, previous, valid, attributes, *, include_pressure=False):
    """Compare the service projection with raw rows, independent of its parser."""
    wind_unit = attributes.get("wind_speed_unit")
    celsius = attributes.get("temperature_unit") == "°C"
    wind = row.get("windSpeed")
    for key, reading, minimum, maximum, factor, unit_ok in (
        ("temperature", "temperature", -273.15, math.inf, 1, celsius),
        ("dew_point", "dewPoint", -273.15, math.inf, 1, celsius),
        ("humidity", "humidity", 0, 100, 1, True),
        (
            "wind_speed",
            "windSpeed",
            0,
            math.inf,
            3.6 if wind_unit == "km/h" else 1,
            wind_unit in {"km/h", "m/s"},
        ),
        ("wind_bearing", "windDirection", 0, 360, 1, True),
        (
            "precipitation",
            "precipitation",
            0,
            math.inf,
            1,
            attributes.get("precipitation_unit") == "mm",
        ),
    ):
        value = row.get(reading)
        permitted = num(value) and minimum <= value <= maximum
        if key == "wind_bearing":
            permitted = permitted and num(wind) and wind > 0
        if key == "precipitation":
            permitted = permitted and (
                row.get("model") == previous.get("model") == "ig" and valid % 3600 == 0
            )
        yield key, value * factor if permitted else None, unit_ok
    if include_pressure:
        pressure = row.get("pressure")
        yield (
            "pressure",
            pressure if num(pressure) and pressure >= 1 else None,
            attributes.get("pressure_unit") == "hPa",
        )
    icon = row.get("icon")
    yield "condition", CONDITIONS.get(icon) if isinstance(icon, str) else None, True


def check(directory):
    raw_obs, raw_forecasts = defaultdict(list), defaultdict(list)
    http, counts, statuses, caps = Counter(), Counter(), Counter(), Counter()
    empty_forecasts, locations, cap_index = Counter(), defaultdict(list), []
    discrepancies = []
    first = last = None
    for event in rows(directory / "provider.jsonl"):
        url = urlsplit(event["url"])
        status = event.get("status", event.get("error", "unknown"))
        http[f"{url.hostname}:{status}"] += 1
        if url.path.endswith("/capbroker/active/category/Met"):
            cap_index.append((epoch(event["finished_utc"]), status))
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
            source = attributes.get("source_product")
            if source == "imo_cap_met":
                receipt = epoch(attributes.get("last_successful_response"))
                if receipt is not None and received_before(cap_index, receipt) == 204:
                    if state["state"] == "0" and attributes.get("alerts") == []:
                        counts["empty_cap_count_matched"] += 1
                    else:
                        compare("empty_cap_count_mismatch", entity, last)
            if entity.endswith(("_observation_selection", "_forecast_selection")):
                selection = (
                    attributes.get("station_id"),
                    attributes.get("selection_reason"),
                )
                changes = locations[entity]
                if not changes or changes[-1][1:] != selection:
                    changes.append((last, *selection))
            if source != "official_aws_10min":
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
                or (
                    key == "d"
                    and (value <= 0 or not num(raw.get("f")) or raw["f"] <= 0)
                )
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
            attributes = forecast_state["attributes"] if forecast_state else {}
            if forecast_state and (
                forecast_state["state"] not in {"unknown", "unavailable"}
                or {
                    "temperature",
                    "dew_point",
                    "humidity",
                    "wind_speed",
                    "wind_bearing",
                    "wind_gust_speed",
                    "pressure",
                    "precipitation",
                }
                & attributes.keys()
            ):
                compare("forecast_used_as_current_weather", entity, last)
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
                empty_forecasts[entity] += 1
                continue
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
            for valid, point in zip(valid_times, forecast, strict=True):
                if valid not in raw_rows:
                    compare("forecast_point_unverified", entity, last, valid=valid)
                    continue
                for key, expected, unit_ok in expected_forecast(
                    raw_rows[valid], raw_rows.get(valid - 3600, {}), valid, attributes
                ):
                    shown = point.get(key)
                    if expected is None:
                        if shown is None:
                            counts[f"forecast_{key}_unknown"] += 1
                            continue
                        matches = False
                    elif key == "condition":
                        matches = shown == expected
                    else:
                        matches = (
                            unit_ok and num(shown) and abs(expected - shown) <= 0.051
                        )
                    if not matches:
                        compare(
                            "forecast_value_mismatch",
                            entity,
                            last,
                            field=key,
                            expected=expected,
                            shown=shown,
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
        "empty_forecasts_by_entity": dict(empty_forecasts),
        "location_transitions": dict(locations),
        "first_discrepancies": discrepancies,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    args = cli.parse_args()
    print(json.dumps(check(args.directory), indent=2))


if __name__ == "__main__":
    main()
