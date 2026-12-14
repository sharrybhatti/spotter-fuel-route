"""US place-name normalisation and lookup.

OPIS truck-stop data and the GeoNames postal-code dataset both use USPS-style
city names ("Mc Calla", "Saint Johns"), but users type "McCalla" or "St. Johns".
`normalize_city` maps all of these spellings to one key.
"""

import csv
import re
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
PLACES_CSV = DATA_DIR / "us_places.csv"

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL",
    "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE",
    "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD",
    "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
}

_ABBREVIATIONS = [
    (r"\bst\b", "saint"),
    (r"\bste\b", "sainte"),
    (r"\bmt\b", "mount"),
    (r"\bft\b", "fort"),
]


def normalize_city(name: str) -> str:
    """Return a spelling-independent key for a city name."""
    s = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    for pattern, replacement in _ABBREVIATIONS:
        s = re.sub(pattern, replacement, s)
    return re.sub(r"\s+", "", s)


@lru_cache(maxsize=1)
def load_places() -> dict[tuple[str, str], tuple[float, float, str]]:
    """(normalized city, state) -> (lat, lon, display name). Loaded once per process."""
    places = {}
    with PLACES_CSV.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            places[(row["key"], row["state"])] = (
                float(row["lat"]),
                float(row["lon"]),
                row["city"],
            )
    return places
