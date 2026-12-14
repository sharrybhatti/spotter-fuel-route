import random
from decimal import Decimal

from django.test import SimpleTestCase

from planner.services.optimizer import (
    Candidate,
    InfeasibleRouteError,
    plan_fuel_stops,
    plan_fuel_stops_greedy,
)


def C(mile, price):
    return Candidate(mile=mile, price=Decimal(str(price)), station=f"S@{mile}")


def stops(plan):
    return [(s.candidate.mile, round(s.gallons, 2)) for s in plan.stops]


def brute_force_cost(cands, route_miles, tank=500, mpg=10, step=10, stop_penalty=0.0):
    """Independent exhaustive search (fuel in 10-mile steps) used to check optimality."""
    stations = sorted(cands, key=lambda c: c.mile)
    inf = float("inf")
    best = {(0, 0): 0.0}  # (station index, fuel on arrival) -> cost; arrive at first empty
    answer = inf
    for i, s in enumerate(stations):
        for fuel in range(0, tank + 1, step):
            if (i, fuel) not in best:
                continue
            for buy in range(0, tank - fuel + 1, step):
                cost = best[(i, fuel)] + buy / mpg * float(s.price) + (stop_penalty if buy else 0)
                total = fuel + buy
                if route_miles - s.mile <= total:
                    answer = min(answer, cost)
                if i + 1 < len(stations):
                    gap = stations[i + 1].mile - s.mile
                    if total >= gap:
                        key = (i + 1, total - gap)
                        best[key] = min(best.get(key, inf), cost)
    return answer


class HandWorkedCases(SimpleTestCase):
    """Small trips whose answers are easy to check on paper ($ = gallons x price)."""

    def test_full_tank_short_trip_needs_no_stops(self):
        plan = plan_fuel_stops([C(100, 3)], 300, start_range_miles=500)
        self.assertEqual(plan.stops, [])
        self.assertEqual(plan.total_cost, Decimal("0.00"))

    def test_buy_just_enough_to_reach_cheaper_station(self):
        # $4 at mile 0, $3 at mile 100, trip 600: 10 gal at $4 + 50 gal at $3.
        plan = plan_fuel_stops([C(0, 4), C(100, 3)], 600, stop_penalty=0)
        self.assertEqual(stops(plan), [(0, 10.0), (100, 50.0)])
        self.assertEqual(plan.total_cost, Decimal("190.00"))

    def test_fill_up_when_fuel_ahead_is_more_expensive(self):
        # $3 at mile 0, $5 at mile 400, trip 700: fill 50 gal, top up 20 gal.
        plan = plan_fuel_stops([C(0, 3), C(400, 5)], 700, stop_penalty=0)
        self.assertEqual(stops(plan), [(0, 50.0), (400, 20.0)])
        self.assertEqual(plan.total_cost, Decimal("250.00"))

    def test_chain_of_cheaper_stations(self):
        plan = plan_fuel_stops([C(0, 4), C(200, 3.5), C(450, 3)], 900, stop_penalty=0)
        self.assertEqual(stops(plan), [(0, 20.0), (200, 25.0), (450, 45.0)])
        self.assertEqual(plan.total_cost, Decimal("302.50"))

    def test_buys_exactly_the_fuel_the_trip_needs(self):
        plan = plan_fuel_stops([C(0, 3), C(300, 3.2), C(700, 2.9)], 1000)
        self.assertAlmostEqual(plan.total_gallons, 100.0, places=2)

    def test_gap_longer_than_a_tank_is_reported(self):
        with self.assertRaisesMessage(InfeasibleRouteError, "mile 0 and mile 600"):
            plan_fuel_stops([C(0, 3), C(600, 3)], 900)

    def test_stations_off_the_route_are_ignored(self):
        plan = plan_fuel_stops([C(0, 3), C(-5, 1), C(950, 1)], 400)
        self.assertEqual(stops(plan), [(0, 40.0)])


class StopPenalty(SimpleTestCase):
    def test_penalty_skips_tiny_top_ups(self):
        # Without a penalty the plan detours for a 1-cent-cheaper station 10 miles on.
        cands = [C(0, 3.00), C(10, 2.99), C(400, 3.10)]
        free = plan_fuel_stops(cands, 450, stop_penalty=0)
        penalised = plan_fuel_stops(cands, 450, stop_penalty=10)
        self.assertEqual(len(free.stops), 2)
        self.assertEqual(len(penalised.stops), 1)

    def test_penalty_is_not_included_in_reported_cost(self):
        plan = plan_fuel_stops([C(0, 3)], 300, stop_penalty=50)
        self.assertEqual(plan.total_cost, Decimal("90.00"))


class Optimality(SimpleTestCase):
    """The API's DP solver against two independent references on random trips."""

    def random_trip(self, rng):
        route = rng.choice(range(600, 2500, 10))
        miles = sorted(rng.sample(range(10, route, 10), rng.randint(3, 14)))
        return [C(0, round(rng.uniform(2.7, 4.5), 3))] + [
            C(m, round(rng.uniform(2.7, 4.5), 3)) for m in miles
        ], route

    def test_matches_textbook_greedy_when_stops_are_free(self):
        rng = random.Random(42)
        checked = 0
        for _ in range(300):
            cands, route = self.random_trip(rng)
            try:
                greedy = plan_fuel_stops_greedy(cands, route)
            except InfeasibleRouteError:
                with self.assertRaises(InfeasibleRouteError):
                    plan_fuel_stops(cands, route, stop_penalty=0)
                continue
            dp = plan_fuel_stops(cands, route, stop_penalty=0)
            self.assertAlmostEqual(float(dp.total_cost), float(greedy.total_cost), delta=0.02)
            checked += 1
        self.assertGreater(checked, 50)

    def test_matches_exhaustive_search(self):
        rng = random.Random(7)
        for penalty in (0.0, 10.0):
            checked = 0
            for _ in range(60):
                cands, route = self.random_trip(rng)
                expected = brute_force_cost(cands, route, stop_penalty=penalty)
                if expected == float("inf"):
                    continue
                plan = plan_fuel_stops(cands, route, stop_penalty=penalty)
                objective = float(plan.total_cost) + penalty * len(plan.stops)
                self.assertAlmostEqual(objective, expected, delta=0.02)
                checked += 1
            self.assertGreater(checked, 10)
