"""Extract minimal public forecast-page evidence from an already downloaded HTML file."""

import argparse
import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path


class PageData(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("id") == "__NEXT_DATA__":
            self.active = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.parts.append(data)


def extract(raw, url, checked_date):
    parser = PageData()
    parser.feed(raw.decode())
    props = json.loads("".join(parser.parts))["props"]["pageProps"]
    station = props["stationForecast"]
    day = station["dailyForecasts"][0]
    return {
        "url": url,
        "checked_date": checked_date,
        "html_sha256": hashlib.sha256(raw).hexdigest(),
        "note": "Public page JSON excerpt, not a collected/versioned API contract. "
        "forecastDate groups a display day; forecastTime belongs to each forecast point, not model issuance.",
        "station_keys": sorted(station),
        "daily_keys": sorted(day),
        "station_id": station["stationId"],
        "sample_day": {
            key: day[key]
            for key in (
                "forecastDate",
                "highestTemperature",
                "lowestTemperature",
                "precipitation",
            )
        },
        "sample_hour": day["hourlyForecasts"][0],
        "sample_day_point_count": len(day["hourlyForecasts"]),
        "chart_point": props["highchartData"]["nextDays"][0],
        "display_units": {
            key: props["_nextI18Next"]["initialI18nStore"]["en"]["common"]["highchart"][
                "title"
            ][key]
            for key in ("precipitation", "wind", "dewPoint", "pressure", "humidity")
        },
        "precipitation_unit_labels": {
            key: props["_nextI18Next"]["initialI18nStore"]["en"]["common"]["highchart"][
                "unit"
            ][key]
            for key in ("mm/hr", "mm/3hr")
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--checked-date", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    value = extract(args.html.read_bytes(), args.url, args.checked_date)
    args.output.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
