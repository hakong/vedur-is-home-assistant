"""Summarise audited temperature evidence, without choosing a source or expiry."""

import argparse
import csv
import json
from pathlib import Path

PRODUCTS = ("official_10min", "gott_latest", "xml_obs_en")


def counts(profile):
    """Partition attempts; numeric coverage must not imply fresh measurements."""
    attempts = profile["request_attempts"]
    successes = profile["successful_response_opportunities"]
    result = {
        "attempts": attempts,
        # Includes transport/HTTP/provider/parser failures; not all are outages.
        "no_usable_response": attempts - successes,
        "station_omitted": profile["omitted_rows"],
        "invalid_record_or_time": profile.get("invalid_provider_record_or_time", 0),
        "no_numeric_temperature": profile.get("no_numeric_temperature", 0),
        "numeric_temperature": profile.get("numeric_temperature", 0),
    }
    if (
        any(type(v) is not int or v < 0 for v in result.values())
        or sum(v for k, v in result.items() if k != "attempts") != attempts
    ):
        raise ValueError("Inconsistent audit counts; expected one outcome per attempt")
    return result


def inventory(audit, stations):
    """One row per selected station/product, including unsampled virtual locations."""
    profiles = {}
    for profile in audit["temperature_profiles"]:
        key = (profile["product"], str(profile["station"]))
        if key in profiles:
            raise ValueError(f"Duplicate station/product profile: {key}")
        profiles[key] = profile
    seen = set()
    rows = []
    for station in stations:
        sid = str(station["station_id"])
        if sid in seen:
            raise ValueError(f"Duplicate station ID: {sid}")
        seen.add(sid)
        for product in PRODUCTS:
            profile = profiles.get((product, sid))
            observed = counts(profile) if profile is not None else None
            sampled = observed is not None and observed["attempts"] > 0
            age = profile.get("poll_temperature_age_minutes", {}) if profile else {}
            numeric = observed["numeric_temperature"] if observed else 0
            if age.get("count", 0) != numeric:
                raise ValueError(
                    f"Temperature/age sample count mismatch: {product}/{sid}"
                )
            rows.append(
                {
                    "station_id": sid,
                    "name": station["name"],
                    "owner": station.get("owner"),
                    "station_type": station.get("type"),
                    "product": product,
                    "evidence": (
                        "numeric_seen"
                        if numeric
                        else "sampled_no_numeric_value"
                        if sampled
                        else "not_sampled"
                    ),
                    **(
                        observed
                        or {
                            key: None
                            for key in (
                                "attempts",
                                "no_usable_response",
                                "station_omitted",
                                "invalid_record_or_time",
                                "no_numeric_temperature",
                                "numeric_temperature",
                            )
                        }
                    ),
                    "numeric_poll_fraction": round(numeric / observed["attempts"], 4)
                    if sampled
                    else None,
                    "numeric_age_median_minutes": age.get("median"),
                    "numeric_age_p95_minutes": age.get("p95"),
                    "numeric_age_max_minutes": age.get("max"),
                    "future_numeric_count": profile.get(
                        "future_temperature_timestamp", 0
                    )
                    if sampled
                    else None,
                    "late_temperature_revisions": profile.get(
                        "temperature_arrives_after_record", 0
                    )
                    if sampled
                    else None,
                    "cutoff_utc": audit["cutoff_utc"],
                }
            )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", required=True, type=Path)
    parser.add_argument("--stations", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    rows = inventory(
        json.loads(args.audit.read_text()), json.loads(args.stations.read_text())
    )
    with args.output.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
