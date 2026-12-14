from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase

from planner.services.geocoding import LocationError, resolve_location
from planner.services.places import normalize_city
from planner.services.stations import StationIndex, get_station_index


class Geocoding(SimpleTestCase):
    def test_city_state(self):
        loc = resolve_location("Chicago, IL")
        self.assertEqual(loc.label, "Chicago, IL")
        self.assertAlmostEqual(loc.lat, 41.85, delta=0.2)

    def test_spelling_variants_match(self):
        self.assertEqual(normalize_city("St. Louis"), normalize_city("Saint Louis"))
        self.assertEqual(normalize_city("McCalla"), normalize_city("Mc Calla"))
        self.assertEqual(resolve_location("st. louis, mo").label, "Saint Louis, MO")

    def test_coordinates(self):
        loc = resolve_location("32.78, -96.80")
        self.assertEqual((loc.lat, loc.lon), (32.78, -96.80))

    def test_rejects_non_us(self):
        for text in ("Toronto, ON", "51.5,-0.12", "Dallas", ""):
            with self.subTest(text=text), self.assertRaises(LocationError):
                resolve_location(text)

    def test_suggests_close_matches(self):
        with self.assertRaisesMessage(LocationError, "Did you mean: Dallas, TX"):
            resolve_location("Dalas, TX")


def station(opis_id, lat, lon, price):
    return SimpleNamespace(opis_id=opis_id, lat=lat, lon=lon, price=Decimal(price))


class Corridor(SimpleTestCase):
    """A straight east-west route along latitude 35 from lon -100 to -99 (~56.7 miles)."""

    route = [[-100.0, 35.0], [-99.0, 35.0]]
    miles = 56.7

    def test_finds_nearby_stations_with_mile_markers(self):
        index = StationIndex(
            [
                station(1, 35.0, -100.0, "3.00"),  # at the start
                station(2, 35.05, -99.5, "3.10"),  # ~3.5 mi off route, halfway
                station(3, 35.5, -99.5, "2.50"),  # ~35 mi off route
            ]
        )
        found = {c.station.opis_id: c for c in index.candidates_along(self.route, self.miles, 10)}
        self.assertEqual(set(found), {1, 2})
        self.assertAlmostEqual(found[1].mile, 0, delta=1)
        self.assertAlmostEqual(found[2].mile, self.miles / 2, delta=1.5)

    def test_wider_radius_includes_farther_stations(self):
        index = StationIndex([station(3, 35.5, -99.5, "2.50")])
        self.assertEqual(index.candidates_along(self.route, self.miles, 10), [])
        self.assertEqual(len(index.candidates_along(self.route, self.miles, 50)), 1)


class StationData(TestCase):
    def test_migration_loads_all_us_stations(self):
        index = get_station_index()
        self.assertEqual(len(index), 6626)
        self.assertTrue(all(s.state not in {"ON", "AB", "BC"} for s in index.stations))
