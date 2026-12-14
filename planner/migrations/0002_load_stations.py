"""Load the pre-built, geocoded station list so `migrate` gives a ready-to-use database."""

import csv
from decimal import Decimal
from pathlib import Path

from django.db import migrations

STATIONS_CSV = Path(__file__).resolve().parent.parent / "data" / "stations.csv"


def load(apps, schema_editor):
    FuelStation = apps.get_model("planner", "FuelStation")
    with STATIONS_CSV.open(encoding="utf-8") as f:
        FuelStation.objects.bulk_create(
            [
                FuelStation(
                    opis_id=int(r["opis_id"]),
                    name=r["name"],
                    address=r["address"],
                    city=r["city"],
                    state=r["state"],
                    rack_id=int(r["rack_id"]),
                    price=Decimal(r["price"]),
                    lat=float(r["lat"]),
                    lon=float(r["lon"]),
                )
                for r in csv.DictReader(f)
            ],
            batch_size=1000,
        )


def unload(apps, schema_editor):
    apps.get_model("planner", "FuelStation").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("planner", "0001_fuelstation")]

    operations = [migrations.RunPython(load, unload)]
