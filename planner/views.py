from django.shortcuts import render
from django.urls import reverse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteQuerySerializer
from .services.geocoding import LocationError
from .services.optimizer import InfeasibleRouteError
from .services.routing import RoutingError
from .services.trip import plan_trip


class RoutePlanView(APIView):
    """GET /api/v1/route/?start=Dallas, TX&finish=Chicago, IL

    Returns the route (GeoJSON), the cheapest fuel stops and the total fuel cost.
    """

    def get(self, request):
        query = RouteQuerySerializer(data=request.query_params)
        if not query.is_valid():
            return Response(
                {"error": "invalid_parameters", "detail": query.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        params = query.validated_data

        try:
            result = plan_trip(**params)
        except LocationError as exc:
            return _error(status.HTTP_400_BAD_REQUEST, "invalid_location", exc)
        except InfeasibleRouteError as exc:
            return _error(status.HTTP_422_UNPROCESSABLE_ENTITY, "no_fuel_in_range", exc)
        except RoutingError as exc:
            return _error(status.HTTP_502_BAD_GATEWAY, "routing_failed", exc)

        result["map_url"] = request.build_absolute_uri(
            reverse("route-map") + "?" + request.GET.urlencode()
        )
        return Response(result)


class HealthView(APIView):
    def get(self, request):
        from .services.stations import get_station_index

        return Response({"status": "ok", "stations_loaded": len(get_station_index())})


def route_map(request):
    """Interactive Leaflet map. The page calls the JSON API with the same query,
    which is served from cache - no extra routing call."""
    return render(request, "planner/map.html")


def _error(code, kind, exc):
    return Response({"error": kind, "detail": str(exc)}, status=code)
