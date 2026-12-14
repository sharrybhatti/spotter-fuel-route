import json
from pathlib import Path
from unittest import mock

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from planner.services.routing import Route, RoutingError, fetch_route

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "dallas_chicago_route.json").read_text())
DALLAS_CHICAGO = Route(
    coordinates=FIXTURE["coordinates"],
    distance_miles=FIXTURE["distance_miles"],
    duration_hours=FIXTURE["duration_hours"],
)
URL = "/api/v1/route/"
PARAMS = {"start": "Dallas, TX", "finish": "Chicago, IL"}


@mock.patch("planner.services.trip.fetch_route", return_value=DALLAS_CHICAGO)
class RoutePlanAPI(TestCase):
    """Uses a recorded Dallas -> Chicago route, so no network calls are made."""

    def setUp(self):
        cache.clear()

    def test_plans_a_trip(self, fetch):
        data = self.client.get(URL, PARAMS).json()
        summary = data["summary"]

        self.assertEqual(data["start"]["resolved"], "Dallas, TX")
        self.assertAlmostEqual(summary["distance_miles"], 967, delta=2)
        self.assertGreaterEqual(summary["fuel_stops"], 1)
        self.assertEqual(data["route"]["geometry"]["type"], "LineString")
        self.assertIn("/map/?", data["map_url"])

        # Totals add up, and every stop stays within one tank of the next.
        stops = data["fuel_stops"]
        self.assertAlmostEqual(sum(s["cost"] for s in stops), summary["total_fuel_cost"], delta=0.05)
        self.assertAlmostEqual(
            summary["fuel_purchased_gallons"] + summary["fuel_from_starting_tank_gallons"],
            summary["fuel_needed_gallons"],
            delta=0.5,
        )
        markers = [0] + [s["mile_marker"] for s in stops] + [summary["distance_miles"]]
        self.assertTrue(all(b - a <= 500 for a, b in zip(markers[:-1], markers[1:], strict=True)))

    def test_one_routing_call_then_served_from_cache(self, fetch):
        first = self.client.get(URL, PARAMS).json()["summary"]
        second = self.client.get(URL, PARAMS).json()["summary"]
        other_settings = self.client.get(URL, {**PARAMS, "stop_penalty": 0}).json()["summary"]

        self.assertEqual(fetch.call_count, 1)
        self.assertEqual((first["routing_calls"], second["routing_calls"]), (1, 0))
        self.assertTrue(second["served_from_cache"])
        self.assertEqual(other_settings["routing_calls"], 0)  # route reused

    def test_zero_penalty_is_never_more_expensive(self, fetch):
        default = self.client.get(URL, PARAMS).json()["summary"]["total_fuel_cost"]
        cheapest = self.client.get(URL, {**PARAMS, "stop_penalty": 0}).json()["summary"]["total_fuel_cost"]
        self.assertLessEqual(cheapest, default)

    def test_full_tank_buys_less_fuel(self, fetch):
        empty = self.client.get(URL, PARAMS).json()["summary"]
        full = self.client.get(URL, {**PARAMS, "start_tank": "full"}).json()["summary"]
        self.assertAlmostEqual(full["fuel_from_starting_tank_gallons"], 50, delta=0.5)
        self.assertLess(full["fuel_purchased_gallons"], empty["fuel_purchased_gallons"])

    def test_input_errors(self, fetch):
        cases = [
            ({"start": "Dalas, TX", "finish": "Chicago, IL"}, "invalid_location"),
            ({"start": "Toronto, ON", "finish": "Chicago, IL"}, "invalid_location"),
            ({"start": "Dallas, TX"}, "invalid_parameters"),
            ({**PARAMS, "start_tank": "half"}, "invalid_parameters"),
            ({**PARAMS, "stop_penalty": -1}, "invalid_parameters"),
        ]
        for params, error in cases:
            with self.subTest(params=params):
                response = self.client.get(URL, params)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"], error)
        fetch.assert_not_called()

    def test_routing_failure_returns_502(self, fetch):
        fetch.side_effect = RoutingError("Routing service returned 503: busy")
        response = self.client.get(URL, PARAMS)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["error"], "routing_failed")

    def test_no_station_in_range_returns_422(self, fetch):
        with mock.patch("planner.services.stations.StationIndex.candidates_along", return_value=[]):
            response = self.client.get(URL, PARAMS)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"], "no_fuel_in_range")

    def test_map_page_and_health(self, fetch):
        page = self.client.get("/map/")
        self.assertContains(page, "leaflet", status_code=200)
        self.assertContains(page, "planner/app.js")
        self.assertEqual(self.client.get("/api/v1/health/").json()["stations_loaded"], 6626)

    def test_station_points_for_the_globe(self, fetch):
        data = self.client.get("/api/v1/stations/points/").json()
        self.assertEqual(data["count"], 6626)
        lat, lon, price = data["points"][0]
        self.assertTrue(18 < lat < 72 and -180 < lon < -66 and price > 0)
        fetch.assert_not_called()


@override_settings(ORS_API_KEY="test-key", ORS_BASE_URL="https://ors.example/ors")
class RoutingClient(SimpleTestCase):
    def response(self, status=200, body=None):
        r = mock.Mock(status_code=status)
        r.json.return_value = body
        return r

    @mock.patch("planner.services.routing.requests.post")
    def test_single_request_parsed(self, post):
        post.return_value = self.response(
            body={
                "features": [
                    {
                        "geometry": {"coordinates": [[-96.8, 32.78], [-87.63, 41.88]]},
                        "properties": {"summary": {"distance": 1609344.0, "duration": 36000}},
                    }
                ]
            }
        )
        route = fetch_route(32.78, -96.8, 41.88, -87.63)

        post.assert_called_once()
        url = post.call_args.args[0]
        self.assertEqual(url, "https://ors.example/ors/v2/directions/driving-car/geojson")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "test-key")
        self.assertEqual(post.call_args.kwargs["json"]["coordinates"][0], [-96.8, 32.78])
        self.assertAlmostEqual(route.distance_miles, 1000.0)
        self.assertAlmostEqual(route.duration_hours, 10.0)

    @mock.patch("planner.services.routing.requests.post")
    def test_provider_error_message(self, post):
        post.return_value = self.response(403, {"error": {"message": "Quota exceeded"}})
        with self.assertRaisesMessage(RoutingError, "403: Quota exceeded"):
            fetch_route(0, 0, 1, 1)

    @mock.patch("planner.services.routing.requests.post", side_effect=requests.Timeout())
    def test_timeout(self, post):
        with self.assertRaisesMessage(RoutingError, "unreachable: Timeout"):
            fetch_route(0, 0, 1, 1)

    @override_settings(ORS_API_KEY="")
    def test_missing_key(self):
        with self.assertRaisesMessage(RoutingError, "ORS_API_KEY is not set"):
            fetch_route(0, 0, 1, 1)
