"""Choose where to buy fuel so the trip costs as little as possible.

Two solvers for the same problem (fixed tank size, constant fuel consumption):

* `plan_fuel_stops` (used by the API) - dynamic programming over the stations
  on the route, with fuel discretised to 0.1 mile. It minimises
      fuel cost + stop_penalty x number_of_stops
  The small per-stop penalty (default $10, roughly a driver's time for a stop)
  stops the plan from pulling over twice in ten miles to save a few cents.
  Runs in O(stations x tank_steps) using NumPy - a few milliseconds.

* `plan_fuel_stops_greedy` - the classic textbook greedy rule, provably optimal
  when stops are free. Kept as a reference: the tests check that the DP with
  stop_penalty=0 always matches it.

Distances are miles along the route; fuel in the tank is tracked as miles of range.
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

EPSILON = 1e-6
FUEL_STEP_MILES = 0.1  # DP resolution


class InfeasibleRouteError(Exception):
    """Raised when a stretch of the route is longer than one tank can cover."""


@dataclass(frozen=True)
class Candidate:
    """A station on the route: `mile` is how far along the route it sits."""

    mile: float
    price: Decimal
    station: object = None  # the FuelStation (or any payload) to report back


@dataclass
class Stop:
    candidate: Candidate
    gallons: float
    cost: Decimal


@dataclass
class FuelPlan:
    stops: list[Stop] = field(default_factory=list)
    total_gallons: float = 0.0
    total_cost: Decimal = Decimal("0")


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _finalise(plan: FuelPlan) -> FuelPlan:
    plan.total_gallons = round(sum(s.gallons for s in plan.stops), 3)
    plan.total_cost = _money(sum((s.cost for s in plan.stops), Decimal("0")))
    return plan


def _purchase(candidate: Candidate, range_miles: float, mpg: float) -> Stop:
    gallons = range_miles / mpg
    return Stop(candidate=candidate, gallons=gallons, cost=Decimal(str(gallons)) * candidate.price)


def _on_route(candidates, route_miles):
    return sorted((c for c in candidates if 0 <= c.mile <= route_miles), key=lambda c: c.mile)


# ---------------------------------------------------------------------------
# Dynamic programming solver (used by the API)
# ---------------------------------------------------------------------------

def plan_fuel_stops(
    candidates: list[Candidate],
    route_miles: float,
    tank_range_miles: float = 500,
    mpg: float = 10,
    start_range_miles: float | None = None,
    stop_penalty: float = 10.0,
) -> FuelPlan:
    """Cheapest fuel plan, counting `stop_penalty` dollars for every stop made.

    start_range_miles: fuel in the tank at the start, in miles of range.
        None (default) = just enough to reach the first station on the route,
        so the rest of the trip's fuel is bought on the way.
    """
    step = FUEL_STEP_MILES
    tank = int(round(tank_range_miles / step))
    levels = np.arange(tank + 1)

    # Stations at the same position: only the cheapest can ever be worth using.
    by_position: dict[int, Candidate] = {}
    for c in _on_route(candidates, route_miles):
        pos = int(round(c.mile / step))
        if pos not in by_position or c.price < by_position[pos].price:
            by_position[pos] = c
    positions = sorted(by_position)
    end = int(round(route_miles / step))

    if start_range_miles is None:
        start_fuel = positions[0] if positions else 0
    else:
        start_fuel = int(round(start_range_miles / step))
    start_fuel = min(start_fuel, tank)

    cost = np.full(tank + 1, np.inf)
    cost[start_fuel] = 0.0
    here = 0
    choices = []  # per station: fuel before buying, indexed by fuel after buying

    for pos in positions:
        cost = _drive(cost, pos - here, here, pos, step)
        candidate = by_position[pos]
        unit_price = float(candidate.price) / mpg * step  # dollars per fuel step

        # Best "buy up to g" option: min over f <= g of cost[f] + (g - f) * unit_price.
        adjusted = cost - levels * unit_price
        best_adjusted = np.minimum.accumulate(adjusted)
        best_from = np.maximum.accumulate(np.where(adjusted <= best_adjusted, levels, 0))
        with_purchase = best_adjusted + levels * unit_price + stop_penalty

        buy = with_purchase < cost - 1e-9
        cost = np.where(buy, with_purchase, cost)
        choices.append(np.where(buy, best_from, levels))
        here = pos

    cost = _drive(cost, end - here, here, end, step)
    final_fuel = int(np.argmin(cost))  # leftover fuel is wasted, so prefer the least

    # Walk back through the stations to recover where fuel was bought.
    stops = []
    fuel_after_buy = final_fuel + (end - here)
    for i in range(len(positions) - 1, -1, -1):
        fuel_before_buy = int(choices[i][fuel_after_buy])
        if fuel_before_buy < fuel_after_buy:
            stops.append(
                _purchase(by_position[positions[i]], (fuel_after_buy - fuel_before_buy) * step, mpg)
            )
        previous = positions[i - 1] if i > 0 else 0
        fuel_after_buy = fuel_before_buy + (positions[i] - previous)

    return _finalise(FuelPlan(stops=stops[::-1]))


def _drive(cost: np.ndarray, distance: int, from_pos: int, to_pos: int, step: float) -> np.ndarray:
    """Shift the cost table by the fuel burned driving `distance` steps."""
    moved = np.full_like(cost, np.inf)
    if distance <= len(cost) - 1:
        moved[: len(cost) - distance] = cost[distance:]
    if not np.isfinite(moved).any():
        raise InfeasibleRouteError(
            f"No fuel station between mile {from_pos * step:.0f} and mile {to_pos * step:.0f} "
            "of the route, and that gap is longer than one tank."
        )
    return moved


# ---------------------------------------------------------------------------
# Greedy reference solver (optimal when stops are free)
# ---------------------------------------------------------------------------

def plan_fuel_stops_greedy(
    candidates: list[Candidate],
    route_miles: float,
    tank_range_miles: float = 500,
    mpg: float = 10,
    start_range_miles: float | None = None,
) -> FuelPlan:
    """At each station: if a cheaper one is within a tank, buy just enough to
    reach it; otherwise fill up and go to the cheapest station within a tank."""
    stations = _on_route(candidates, route_miles)
    if start_range_miles is None:
        start_range_miles = stations[0].mile if stations else 0.0
    fuel = min(start_range_miles, tank_range_miles)

    plan = FuelPlan()
    position = 0.0
    current: Candidate | None = None  # None = at the start, where we cannot buy

    while True:
        if current is None:
            if route_miles - position <= fuel + EPSILON:
                break
            reachable = [s for s in stations if s.mile - position <= fuel + EPSILON]
            if not reachable:
                raise InfeasibleRouteError("No fuel station is reachable from the start.")
            fuel -= reachable[0].mile - position
            position, current = reachable[0].mile, reachable[0]
            continue

        in_reach = [s for s in stations if position < s.mile <= position + tank_range_miles + EPSILON]
        cheaper = next((s for s in in_reach if s.price < current.price), None)

        if cheaper is not None:
            target, next_stop = cheaper.mile, cheaper
        elif route_miles - position <= tank_range_miles + EPSILON:
            target, next_stop = route_miles, None
        elif in_reach:
            next_stop = min(in_reach, key=lambda s: (s.price, -s.mile))
            target = position + tank_range_miles
        else:
            raise InfeasibleRouteError(
                f"No fuel station within {tank_range_miles:.0f} miles after mile {position:.0f}."
            )

        needed = target - position - fuel
        if needed > EPSILON:
            if plan.stops and plan.stops[-1].candidate is current:
                extra = _purchase(current, needed, mpg)
                plan.stops[-1].gallons += extra.gallons
                plan.stops[-1].cost += extra.cost
            else:
                plan.stops.append(_purchase(current, needed, mpg))
            fuel += needed

        if next_stop is None:
            break
        fuel -= next_stop.mile - position
        position, current = next_stop.mile, next_stop

    return _finalise(plan)
