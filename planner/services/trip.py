"""Plan a trip end to end: geocode -> route (cached) -> stations on route -> fuel plan."""

import hashlib
import time
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from django.conf import settings
from django.core.cache import cache

from .geocoding import resolve_location
from .optimizer import InfeasibleRouteError, plan_fuel_stops
from .routing import Route, fetch_route
from .stations import get_station_index

# If a stretch of the route has no station within the normal radius, widen the
# search step by step before giving up (stations are geocoded to city level).
RADIUS_STEPS_MILES = (settings.STATION_SEARCH_RADIUS_MILES, 25, 50)
CACHE_VERSION = "v1"


def plan_trip(start: str, finish: str, start_tank: str = "empty", stop_penalty: float = 10.0) -> dict:
    started = time.perf_counter()
    origin, destination = resolve_location(start), resolve_location(finish)

    result_key = _key("plan", origin.lat, origin.lon, destination.lat, destination.lon, start_tank, stop_penalty)
    cached = cache.get(result_key)
    if cached is not None:
        cached["summary"].update(routing_calls=0, served_from_cache=True,
                                 computed_in_ms=_elapsed_ms(started))
        return cached

    route, routing_calls = _get_route(origin, destination)
    start_range = settings.VEHICLE_RANGE_MILES if start_tank == "full" else None

    index = get_station_index()
    for radius in RADIUS_STEPS_MILES:
        candidates = index.candidates_along(route.coordinates, route.distance_miles, radius)
        try:
            plan = plan_fuel_stops(
                candidates,
                route.distance_miles,
                tank_range_miles=settings.VEHICLE_RANGE_MILES,
                mpg=settings.VEHICLE_MPG,
                start_range_miles=start_range,
                stop_penalty=stop_penalty,
            )
            break
        except InfeasibleRouteError:
            if radius == RADIUS_STEPS_MILES[-1]:
                raise

    fuel_needed = route.distance_miles / settings.VEHICLE_MPG
    total_cost = plan.total_cost
    result = {
        "start": _place(start, origin),
        "finish": _place(finish, destination),
        "summary": {
            "distance_miles": round(route.distance_miles, 1),
            "drive_time_hours": round(route.duration_hours, 1),
            "vehicle": {"range_miles": settings.VEHICLE_RANGE_MILES, "mpg": settings.VEHICLE_MPG},
            "start_tank": start_tank,
            "fuel_needed_gallons": round(fuel_needed, 2),
            "fuel_from_starting_tank_gallons": round(max(fuel_needed - plan.total_gallons, 0), 2),
            "fuel_purchased_gallons": round(plan.total_gallons, 2),
            "total_fuel_cost": float(total_cost),
            "average_price_paid": (
                float(_round(total_cost / Decimal(str(plan.total_gallons)), "0.001"))
                if plan.total_gallons else None
            ),
            "fuel_stops": len(plan.stops),
            "stop_penalty": stop_penalty,
            "stations_considered": len(candidates),
            "search_radius_miles": radius,
            "routing_calls": routing_calls,
            "served_from_cache": False,
        },
        "fuel_stops": [
            {
                "stop": i,
                "opis_id": s.candidate.station.opis_id,
                "name": s.candidate.station.name,
                "address": s.candidate.station.address,
                "city": s.candidate.station.city,
                "state": s.candidate.station.state,
                "lat": s.candidate.station.lat,
                "lon": s.candidate.station.lon,
                "mile_marker": round(s.candidate.mile, 1),
                "price_per_gallon": float(_round(s.candidate.price, "0.001")),
                "gallons": round(s.gallons, 2),
                "cost": float(_round(s.cost, "0.01")),
            }
            for i, s in enumerate(plan.stops, start=1)
        ],
        "route": {
            "type": "Feature",
            "properties": {"distance_miles": round(route.distance_miles, 1)},
            "geometry": {"type": "LineString", "coordinates": simplify_line(route.coordinates)},
        },
    }
    cache.set(result_key, result)
    result["summary"]["computed_in_ms"] = _elapsed_ms(started)
    return result


def _get_route(origin, destination) -> tuple[Route, int]:
    """The only external call. Cached so the same trip never hits the API twice."""
    key = _key("route", settings.ORS_PROFILE, origin.lat, origin.lon, destination.lat, destination.lon)
    route = cache.get(key)
    if route is not None:
        return route, 0
    route = fetch_route(origin.lat, origin.lon, destination.lat, destination.lon)
    cache.set(key, route)
    return route, 1


def simplify_line(coords, tolerance_deg: float = 0.0005) -> list[list[float]]:
    """Ramer-Douglas-Peucker. ~50 m tolerance: thousands of points -> a few hundred,
    which keeps the JSON small while the drawn line looks identical."""
    points = np.asarray(coords, dtype=float)
    if len(points) < 3:
        return points.round(5).tolist()
    keep = np.zeros(len(points), dtype=bool)
    keep[[0, -1]] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        if last - first < 2:
            continue
        a, b = points[first], points[last]
        segment = points[first + 1:last]
        ab = b - a
        length = np.hypot(*ab)
        if length == 0:
            dist = np.hypot(*(segment - a).T)
        else:
            dist = np.abs(ab[0] * (segment[:, 1] - a[1]) - ab[1] * (segment[:, 0] - a[0])) / length
        i = int(np.argmax(dist))
        if dist[i] > tolerance_deg:
            split = first + 1 + i
            keep[split] = True
            stack += [(first, split), (split, last)]
    return points[keep].round(5).tolist()


def _place(query, location) -> dict:
    return {"query": query, "resolved": location.label, "lat": location.lat, "lon": location.lon}


def _key(kind, *parts) -> str:
    raw = ":".join(f"{p:.5f}" if isinstance(p, float) else str(p) for p in parts)
    return f"{CACHE_VERSION}:{kind}:{hashlib.sha1(raw.encode()).hexdigest()}"


def _round(value: Decimal, places: str) -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
