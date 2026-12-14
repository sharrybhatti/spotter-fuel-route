"""Turn user input into coordinates without calling any external API.

Accepted formats:
    "Chicago, IL"          city + two-letter state
    "41.8781,-87.6298"     latitude,longitude
"""

import difflib
import re
from dataclasses import dataclass

from .places import US_STATES, load_places, normalize_city

# Continental US + Alaska + Hawaii, loosely.
US_BOUNDS = {"lat": (18.0, 72.0), "lon": (-180.0, -66.0)}

_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class LocationError(ValueError):
    """Input could not be resolved to a US location."""


@dataclass(frozen=True)
class Location:
    label: str
    lat: float
    lon: float


def resolve_location(text: str) -> Location:
    if not text or not text.strip():
        raise LocationError("Location is required, e.g. 'Dallas, TX' or '32.78,-96.80'.")

    match = _COORD_RE.match(text)
    if match:
        lat, lon = float(match.group(1)), float(match.group(2))
        if not (
            US_BOUNDS["lat"][0] <= lat <= US_BOUNDS["lat"][1]
            and US_BOUNDS["lon"][0] <= lon <= US_BOUNDS["lon"][1]
        ):
            raise LocationError(f"'{text}' is outside the USA.")
        return Location(label=f"{lat:.5f},{lon:.5f}", lat=lat, lon=lon)

    if "," not in text:
        raise LocationError(f"Use 'City, ST' format, e.g. 'Dallas, TX' (got '{text}').")
    city, state = (part.strip() for part in text.rsplit(",", 1))
    state = state.upper()
    if state not in US_STATES:
        raise LocationError(f"'{state}' is not a US state code.")

    places = load_places()
    found = places.get((normalize_city(city), state))
    if found is None:
        raise LocationError(_not_found_message(city, state, places))
    lat, lon, name = found
    return Location(label=f"{name}, {state}", lat=lat, lon=lon)


def _not_found_message(city, state, places) -> str:
    names_in_state = {name: key for (key, st), (_, _, name) in places.items() if st == state}
    close = difflib.get_close_matches(city.title(), names_in_state, n=3, cutoff=0.75)
    hint = f" Did you mean: {', '.join(f'{c}, {state}' for c in close)}?" if close else ""
    return f"Could not find '{city}, {state}'.{hint}"
