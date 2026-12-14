# Fuel Route Planner

[![CI](https://github.com/sharrybhatti/spotter-fuel-route/actions/workflows/ci.yml/badge.svg)](https://github.com/sharrybhatti/spotter-fuel-route/actions/workflows/ci.yml)

A Django API that takes a start and finish in the USA and returns the driving route, the
cheapest places to buy fuel along it (500-mile tank, 10 mpg), and the total fuel cost.

- **One routing API call per trip**, and zero for any trip already seen (it is cached).
- **Optimal stop selection**: dynamic programming, checked in tests against an exhaustive search.
- **Fast**: everything except the routing call takes ~50–150 ms; cached trips return in under 10 ms.

![Landing page: a 3-D globe of all 6,626 truck stops, coloured by diesel price](docs/ui-hero.png)

![Los Angeles to New York: 6 fuel stops, $794.31](docs/ui-la-ny.png)

---

## Quick start

**Docker**

```bash
cp .env.example .env          # add your free OpenRouteService key (ORS_API_KEY)
docker compose up --build
```

**Local (Python 3.12+)**

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # add ORS_API_KEY
python manage.py migrate                               # also loads the 6,626 fuel stations
python manage.py runserver
```

Then open:

- **API:** http://127.0.0.1:8000/api/v1/route/?start=Dallas,%20TX&finish=Chicago,%20IL
- **App:** http://127.0.0.1:8000/ (or a direct link: http://127.0.0.1:8000/map/?start=Dallas,%20TX&finish=Chicago,%20IL)
- **Swagger UI:** http://127.0.0.1:8000/api/docs/ (interactive "Try it out" console; OpenAPI schema at `/api/schema/`).
- **Postman:** import `postman_collection.json` (7 requests with built-in checks).

A free key comes from https://account.heigit.org (OpenRouteService moved from
`api.openrouteservice.org` to `api.heigit.org` in November 2026; the base URL is configurable).

---

## API

### `GET /api/v1/route/`

| Parameter      | Required | Default | Description |
|----------------|----------|---------|-------------|
| `start`        | yes      |         | `City, ST` (e.g. `Dallas, TX`) or `lat,lon` |
| `finish`       | yes      |         | same format |
| `start_tank`   | no       | `empty` | `empty`: all fuel for the trip is bought on the way. `full`: leave with 500 miles of range. |
| `stop_penalty` | no       | `10`    | Dollars counted per stop when choosing stops (0–100). `0` = cheapest fuel regardless of how many stops. Not included in the reported cost. |

Response (Dallas, TX → Chicago, IL, route coordinates shortened):

```json
{
  "start":  { "query": "Dallas, TX",  "resolved": "Dallas, TX",  "lat": 32.78856, "lon": -96.78716 },
  "finish": { "query": "Chicago, IL", "resolved": "Chicago, IL", "lat": 41.85421, "lon": -87.67605 },
  "summary": {
    "distance_miles": 967.1,
    "drive_time_hours": 15.2,
    "vehicle": { "range_miles": 500, "mpg": 10 },
    "start_tank": "empty",
    "fuel_needed_gallons": 96.71,
    "fuel_from_starting_tank_gallons": 0.0,
    "fuel_purchased_gallons": 96.71,
    "total_fuel_cost": 283.28,
    "average_price_paid": 2.929,
    "fuel_stops": 2,
    "stop_penalty": 10.0,
    "stations_considered": 188,
    "search_radius_miles": 10,
    "routing_calls": 1,
    "served_from_cache": false,
    "computed_in_ms": 1623
  },
  "fuel_stops": [
    { "stop": 1, "opis_id": 72773, "name": "RaceTrac #2626", "address": "I-20 Exit 472",
      "city": "Dallas", "state": "TX", "lat": 32.78856, "lon": -96.78716,
      "mile_marker": 0.0, "price_per_gallon": 2.864, "gallons": 50.0, "cost": 143.2 },
    { "stop": 2, "opis_id": 64617, "name": "SHELL", "address": "I-55, EXIT 48",
      "city": "Osceola", "state": "AR", "lat": 35.7019, "lon": -89.9798,
      "mile_marker": 486.3, "price_per_gallon": 2.999, "gallons": 46.71, "cost": 140.08 }
  ],
  "route": { "type": "Feature", "geometry": { "type": "LineString", "coordinates": [[-96.78726, 32.78865], "..."] } },
  "map_url": "http://127.0.0.1:8000/map/?start=Dallas%2C+TX&finish=Chicago%2C+IL"
}
```

- `route` is a GeoJSON Feature, usable directly in any map library.
- `map_url` opens an interactive Leaflet map of the same trip. The page reads the cached result, so it does not call the routing API again.

**Errors** all use the shape `{"error": "...", "detail": "..."}`:

| Status | `error` | When |
|---|---|---|
| 400 | `invalid_parameters` | missing or invalid query parameters |
| 400 | `invalid_location` | unknown or non-US place, e.g. *"Could not find 'Dalas, TX'. Did you mean: Dallas, TX?"* |
| 422 | `no_fuel_in_range` | some stretch of the route has no station within one tank |
| 502 | `routing_failed` | the routing provider failed or timed out |

`GET /api/v1/health/` returns `{"status": "ok", "stations_loaded": 6626}`.
`GET /api/v1/stations/points/` returns every station as `[lat, lon, price]` (used by the globe).

### Front end (`/map/`)

A single page that only consumes the JSON API above:

- **Landing:** a three.js globe built from the data itself. Each of the 6,626 points is a truck stop, coloured by diesel price (green = cheap, red = expensive).
- **Planning:** GSAP drives the transitions. The request is sent at the same moment the transition starts, so the routing call overlaps the animation.
- **Results:**
  - The globe shrinks into the side panel and turns to show the route.
  - A Leaflet map draws the route, then drops in numbered stop pins.
  - The panel shows the totals, a tank-level chart (fuel draining and refilling along the trip) and a timeline of the stops.
- **Accessibility:** respects `prefers-reduced-motion`.

---

## How it works

```
start, finish ──► geocode locally ──► routing API (1 call, cached) ──► stations along the route ──► choose stops ──► JSON + map
                   (no API call)          OpenRouteService               KD-tree, ~50 ms             DP, ~10 ms
```

### 1. Station data, prepared once (`python manage.py build_stations`)

The provided CSV has no coordinates, so it is geocoded offline, once. The output is committed,
and the API never geocodes a station at request time.

| Step | Result |
|---|---|
| Rows in the CSV | 8,151 |
| Canadian rows removed (AB, ON, BC, …) | 620 |
| Repeated OPIS IDs (several price feeds per stop) | lowest price kept: a driver pays the cheapest one |
| Unique US stations | **6,626** |
| City/state pairs geocoded | **100%**, using the GeoNames US postal places dataset |

The OPIS file uses USPS-style city names ("Mc Calla", "Saint Johns"), the same convention as
the GeoNames postal data, so a normalised name match covers every station. The same table
(29,541 US places) geocodes the user's `start` and `finish`, which is why no external
geocoding call is needed. A data migration loads `stations.csv`, so `migrate` alone gives a
ready database.

### 2. Routing: one external call (`planner/services/routing.py`)

A single `POST` to OpenRouteService returns the full route line and its road distance. It
has a timeout and turns provider errors into readable messages. Both the route and the final
result are cached:

- **Same trip again:** answered from cache, with no routing call and no computation.
- **Same trip with a different `stop_penalty` or `start_tank`:** re-optimised on the cached route, with no routing call.

### 3. Stations along the route (`planner/services/stations.py`)

All stations are held in memory as NumPy arrays, loaded once per process. For each trip:

1. Densify the route line so its points are at most 1 mile apart. Then compute the cumulative distance at each point, scaled to the provider's road distance.
2. Build a KD-tree on the route points (3-D unit-sphere coordinates).
3. Pre-filter stations to the route's bounding box. For each remaining station, find its nearest route point.
   - Stations within **10 miles** become candidates.
   - Each candidate's `mile_marker` is the distance along the route at that nearest point.
4. If some stretch has no station within a tank, widen the radius automatically (10 → 25 → 50 miles) before reporting an error.

### 4. Choosing the stops (`planner/services/optimizer.py`)

This is the "gas station problem": a fixed tank and constant consumption, with prices that differ by location.

- **The textbook greedy rule** is optimal when stops are free:
  - If a cheaper station is within one tank, buy just enough to reach it.
  - Otherwise fill up, and drive to the cheapest station within reach.
- **The problem with it in practice:** on real routes the cheapest plan stops twice in ten miles to save a few cents (Dallas → Chicago: 7 stops, including 0.1-gallon top-ups). No driver would do that.
- **What the API uses instead:** a **dynamic program** that minimises `fuel cost + stop_penalty × stops`.
  - Fuel is discretised to 0.1 mile.
  - Each station is one vectorised step (a running minimum over fuel levels), so it runs in O(stations × tank steps), about 10 ms.
  - With the default $10 penalty, Dallas → Chicago becomes 2 stops for $283.28. The fuel-only optimum is $275.07 with 6 stops.
  - Setting `stop_penalty=0` returns the fuel-only optimum.

**How optimality is tested:**
- **Against the greedy rule:** with `stop_penalty=0`, the DP matches it on 300 random trips.
- **Against an exhaustive search:** with and without a penalty, the DP matches a separate exhaustive search on random trips.

---

## Performance

Measured locally with the real OpenRouteService API:

| Trip | Miles | Routing call | Our processing | Cached repeat | Stops | Fuel cost |
|---|---|---|---|---|---|---|
| Dallas, TX → Chicago, IL | 967 | ~1.5 s | ~60 ms | < 10 ms | 2 | $283.28 |
| Los Angeles, CA → New York, NY | 2,796 | ~1.8 s | ~120 ms | < 10 ms | 6 | $794.31 |
| Seattle, WA → Miami, FL | 3,322 | ~1.6 s | ~210 ms | < 10 ms | 8 | $1,025.36 |
| Austin, TX → Houston, TX | 169 | ~0.9 s | ~1 ms | < 10 ms | 1 | $49.47 |

The routing provider is almost all of the time on a first request. Responses are about 13 KB,
because the route line is simplified with Ramer–Douglas–Peucker (~50 m tolerance, 5,000+ points
down to ~600).

---

## Assumptions and limitations

- **Station locations are city-level.** The CSV has a highway and exit but no coordinates, so each station uses its city's position. The 10-mile corridor absorbs that error. A detour off the route to reach a station is not added to the distance.
- **Prices:** for repeated OPIS IDs the lowest listed price is used.
- **Starting fuel:**
  - `start_tank=empty` means the truck has just enough fuel to reach the first station on the route, so the trip's fuel is bought on the way.
  - Where the data has no station near the start (Los Angeles has very few), the fuel used before the first station is reported separately as `fuel_from_starting_tank_gallons`, not hidden.
- **Vehicle:** a car routing profile (`driving-car`) by default. `ORS_PROFILE=driving-hgv` switches to truck routing.
- **Cache:** in-memory per process (one gunicorn process, 8 threads). A multi-process deployment would use Redis instead.

---

## Tests

```bash
python manage.py test planner      # 31 tests, ~6 s, no network or API key needed
ruff check . && ruff format --check .
```

The API tests use a recorded Dallas → Chicago route, so the routing provider is never called.
CI runs lint, Django checks and the tests on every push.

---

## Project layout

```
fuelroute/                     Django project (settings read from .env)
planner/
  data/                        source CSV, stations.csv (geocoded), us_places.csv
  management/commands/
    build_stations.py          one-time data preparation
  migrations/0002_load_stations.py
  services/
    places.py                  name normalisation, US places table
    geocoding.py               start/finish -> coordinates (offline)
    routing.py                 the single OpenRouteService call
    stations.py                stations along the route (KD-tree)
    optimizer.py               DP solver + greedy reference
    trip.py                    ties it together, caching, response
  views.py, serializers.py, urls.py
  templates/planner/map.html   single-page UI
  static/planner/app.js, app.css   three.js globe, GSAP animations, Leaflet map
  tests/                       optimizer, geocoding, corridor, API, routing client
postman_collection.json, Dockerfile, docker-compose.yml, .github/workflows/ci.yml
```

## Data and credits

- **Fuel prices:** provided by Spotter (OPIS truck-stop data).
- **City coordinates:** [GeoNames](https://www.geonames.org/) US postal codes, CC BY 4.0.
- **Routing:** [OpenRouteService](https://openrouteservice.org/) by HeiGIT.
- **Map tiles:** © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, via [Leaflet](https://leafletjs.com/).
