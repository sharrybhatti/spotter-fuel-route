"""The single external call: driving route from OpenRouteService (free tier)."""

from dataclasses import dataclass

import requests
from django.conf import settings

ORS_URL = "{base}/v2/directions/{profile}/geojson"
METERS_PER_MILE = 1609.344


class RoutingError(Exception):
    """The routing provider could not return a route."""


@dataclass(frozen=True)
class Route:
    coordinates: list[list[float]]  # [[lon, lat], ...] as returned in GeoJSON
    distance_miles: float
    duration_hours: float


def fetch_route(start_lat, start_lon, end_lat, end_lon) -> Route:
    """One HTTP request. Returns the full-resolution route line and its length."""
    if not settings.ORS_API_KEY:
        raise RoutingError("ORS_API_KEY is not set. Add it to your .env file.")

    try:
        response = requests.post(
            ORS_URL.format(base=settings.ORS_BASE_URL.rstrip("/"), profile=settings.ORS_PROFILE),
            json={
                "coordinates": [[start_lon, start_lat], [end_lon, end_lat]],
                "instructions": False,  # we only need the line, keeps the response small
            },
            headers={"Authorization": settings.ORS_API_KEY},
            timeout=settings.ORS_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise RoutingError(f"Routing service unreachable: {exc.__class__.__name__}") from exc

    if response.status_code != 200:
        try:
            detail = response.json().get("error", {})
            detail = detail.get("message", detail) if isinstance(detail, dict) else detail
        except ValueError:
            detail = response.text[:200]
        raise RoutingError(f"Routing service returned {response.status_code}: {detail}")

    feature = response.json()["features"][0]
    summary = feature["properties"]["summary"]
    return Route(
        coordinates=feature["geometry"]["coordinates"],
        distance_miles=summary["distance"] / METERS_PER_MILE,
        duration_hours=summary["duration"] / 3600,
    )
