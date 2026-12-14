"""Offline data preparation: clean the OPIS price file and attach coordinates.

Run once; the outputs are committed so the API never geocodes at request time.

    python manage.py build_stations

Produces:
    planner/data/us_places.csv  - US city/state -> lat/lon (used to geocode user input)
    planner/data/stations.csv   - cleaned, de-duplicated US stations with lat/lon
"""

import csv
import io
import zipfile
from collections import defaultdict
from decimal import Decimal

import requests
from django.core.management.base import BaseCommand, CommandError

from planner.services.places import DATA_DIR, PLACES_CSV, US_STATES, normalize_city

RAW_CSV = DATA_DIR / "fuel-prices-for-be-assessment.csv"
STATIONS_CSV = DATA_DIR / "stations.csv"
GEONAMES_URL = "https://download.geonames.org/export/zip/US.zip"  # CC BY 4.0


class Command(BaseCommand):
    help = "Clean the fuel price CSV and geocode stations to city level (offline, one-time)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--geonames-file",
            help="Path to an extracted GeoNames US.txt (skips the download).",
        )

    def handle(self, *args, **options):
        places = self._build_places(options.get("geonames_file"))
        self._write_places(places)
        report = self._build_stations(places)
        for label, value in report.items():
            self.stdout.write(f"{label:<38}{value}")
        self.stdout.write(self.style.SUCCESS(f"Wrote {STATIONS_CSV.name} and {PLACES_CSV.name}"))

    # -- places -----------------------------------------------------------------

    def _read_geonames(self, path):
        if path:
            with open(path, encoding="utf-8") as f:
                return f.read()
        self.stdout.write(f"Downloading {GEONAMES_URL} ...")
        resp = requests.get(GEONAMES_URL, timeout=60)
        resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            return z.read("US.txt").decode("utf-8")

    def _build_places(self, path):
        """Average the ZIP-code centroids of each city to get one point per city."""
        points = defaultdict(list)
        names = {}
        for line in self._read_geonames(path).splitlines():
            cols = line.split("\t")
            city, state, lat, lon = cols[2], cols[4], cols[9], cols[10]
            if state not in US_STATES or not lat or not lon:
                continue
            key = (normalize_city(city), state)
            points[key].append((float(lat), float(lon)))
            names.setdefault(key, city)
        return {
            key: (
                round(sum(p[0] for p in pts) / len(pts), 5),
                round(sum(p[1] for p in pts) / len(pts), 5),
                names[key],
            )
            for key, pts in points.items()
        }

    def _write_places(self, places):
        with PLACES_CSV.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["key", "city", "state", "lat", "lon"])
            for (key, state), (lat, lon, city) in sorted(places.items(), key=lambda x: (x[0][1], x[0][0])):
                w.writerow([key, city, state, lat, lon])

    # -- stations ---------------------------------------------------------------

    def _build_stations(self, places):
        if not RAW_CSV.exists():
            raise CommandError(f"Missing {RAW_CSV}")

        with RAW_CSV.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))

        non_us = 0
        unmatched = set()
        stations = {}
        for row in rows:
            state = row["State"].strip()
            if state not in US_STATES:
                non_us += 1
                continue
            city = row["City"].strip()
            place = places.get((normalize_city(city), state))
            if place is None:
                unmatched.add((city, state))
                continue

            opis_id = int(row["OPIS Truckstop ID"])
            price = Decimal(row["Retail Price"].strip())
            current = stations.get(opis_id)
            # Several rows per stop = several price feeds; a driver pays the lowest.
            if current is None or price < current["price"]:
                stations[opis_id] = {
                    "opis_id": opis_id,
                    "name": " ".join(row["Truckstop Name"].split()),
                    "address": " ".join(row["Address"].split()),
                    "city": city,
                    "state": state,
                    "rack_id": int(row["Rack ID"]),
                    "price": price,
                    "lat": place[0],
                    "lon": place[1],
                }

        with STATIONS_CSV.open("w", newline="", encoding="utf-8") as f:
            fields = ["opis_id", "name", "address", "city", "state", "rack_id", "price", "lat", "lon"]
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for opis_id in sorted(stations):
                w.writerow(stations[opis_id])

        return {
            "Rows in source file:": len(rows),
            "Rows dropped (Canada):": non_us,
            "US city/state pairs not geocoded:": len(unmatched),
            "Unique US stations written:": len(stations),
            "Places in lookup table:": len(places),
        }
