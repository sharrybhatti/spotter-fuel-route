"""Find the fuel stations that lie along a route, and where along it they are.

All 6,600 stations are loaded into NumPy arrays once per process. For a request:
  1. Densify the route line so consecutive points are at most ~1 mile apart.
  2. Build a KD-tree on those route points (3-D unit-sphere coordinates, so
     straight-line distance in the tree is a monotonic proxy for great-circle distance).
  3. Pre-filter stations to the route's bounding box, then query each one's
     nearest route point. Stations within the search radius become candidates,
     and their "mile" is the cumulative route distance at that nearest point.
Total cost is a few milliseconds even for a coast-to-coast route.
"""

from decimal import Decimal
from functools import lru_cache

import numpy as np
from scipy.spatial import cKDTree

from planner.models import FuelStation

from .optimizer import Candidate

EARTH_RADIUS_MILES = 3958.8
MAX_SEGMENT_MILES = 1.0


def _to_unit_xyz(lat_deg: np.ndarray, lon_deg: np.ndarray) -> np.ndarray:
    lat, lon = np.radians(lat_deg), np.radians(lon_deg)
    return np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))


def _haversine_miles(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


class StationIndex:
    def __init__(self, stations: list[FuelStation]):
        self.stations = stations
        self.lat = np.array([s.lat for s in stations])
        self.lon = np.array([s.lon for s in stations])
        self.prices = [Decimal(s.price) for s in stations]
        self.xyz = _to_unit_xyz(self.lat, self.lon)

    def __len__(self):
        return len(self.stations)

    def candidates_along(self, route_coords, route_miles: float, radius_miles: float) -> list[Candidate]:
        """Stations within `radius_miles` of the route, with their mile position on it."""
        route = np.asarray(route_coords, dtype=float)  # [[lon, lat], ...]
        lat, lon = _densify(route[:, 1], route[:, 0])

        seg = _haversine_miles(lat[:-1], lon[:-1], lat[1:], lon[1:])
        cumulative = np.concatenate(([0.0], np.cumsum(seg)))
        if cumulative[-1] > 0:
            # Scale to the provider's road distance so mile markers add up exactly.
            cumulative *= route_miles / cumulative[-1]

        # Cheap bounding-box pre-filter (1 degree of latitude ~ 69 miles).
        pad_lat = radius_miles / 69.0
        pad_lon = radius_miles / (69.0 * max(np.cos(np.radians(np.abs(lat).max())), 0.2))
        in_box = np.nonzero(
            (self.lat >= lat.min() - pad_lat)
            & (self.lat <= lat.max() + pad_lat)
            & (self.lon >= lon.min() - pad_lon)
            & (self.lon <= lon.max() + pad_lon)
        )[0]
        if in_box.size == 0:
            return []

        tree = cKDTree(_to_unit_xyz(lat, lon))
        chord, nearest = tree.query(self.xyz[in_box])
        distance_miles = 2 * EARTH_RADIUS_MILES * np.arcsin(np.clip(chord / 2, 0, 1))

        keep = distance_miles <= radius_miles
        return [
            Candidate(
                mile=float(cumulative[route_idx]),
                price=self.prices[station_idx],
                station=self.stations[station_idx],
            )
            for station_idx, route_idx in zip(in_box[keep], nearest[keep], strict=True)
        ]


def _densify(lat: np.ndarray, lon: np.ndarray):
    """Insert points so no segment is longer than MAX_SEGMENT_MILES."""
    seg = _haversine_miles(lat[:-1], lon[:-1], lat[1:], lon[1:])
    pieces = np.maximum(np.ceil(seg / MAX_SEGMENT_MILES).astype(int), 1)
    # Vectorised: for each output point, which segment it is on and how far along.
    seg_idx = np.repeat(np.arange(len(seg)), pieces)
    first_in_seg = np.repeat(np.cumsum(pieces) - pieces, pieces)
    t = (np.arange(pieces.sum()) - first_in_seg) / np.repeat(pieces, pieces)
    out_lat = lat[seg_idx] + (lat[seg_idx + 1] - lat[seg_idx]) * t
    out_lon = lon[seg_idx] + (lon[seg_idx + 1] - lon[seg_idx]) * t
    return np.append(out_lat, lat[-1]), np.append(out_lon, lon[-1])


@lru_cache(maxsize=1)
def get_station_index() -> StationIndex:
    """Built once per process from the database (about 6,600 rows)."""
    return StationIndex(list(FuelStation.objects.all()))
