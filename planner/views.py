from django.shortcuts import render
from django.urls import reverse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteQuerySerializer
from .services.geocoding import LocationError
from .services.optimizer import InfeasibleRouteError
from .services.routing import RoutingError
from .services.stations import get_station_index
from .services.trip import plan_trip


class RoutePlanView(APIView):
    """GET /api/v1/route/?start=Dallas, TX&finish=Chicago, IL

    Returns the route (GeoJSON), the cheapest fuel stops and the total fuel cost.
    """

    @extend_schema(
        summary="Plan a trip with the cheapest fuel stops",
        parameters=[RouteQuerySerializer],
        responses={
            200: OpenApiResponse(OpenApiTypes.OBJECT, description="Route, fuel stops, total cost"),
            400: OpenApiResponse(OpenApiTypes.OBJECT, description="invalid_parameters / invalid_location"),
            422: OpenApiResponse(OpenApiTypes.OBJECT, description="no_fuel_in_range"),
            502: OpenApiResponse(OpenApiTypes.OBJECT, description="routing_failed"),
        },
    )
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

        result["map_url"] = request.build_absolute_uri(reverse("route-map") + "?" + request.GET.urlencode())
        return Response(result)


class HealthView(APIView):
    @extend_schema(summary="Health check", responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response({"status": "ok", "stations_loaded": len(get_station_index())})


class StationPointsView(APIView):
    """Compact [lat, lon, price] list of every station, used by the 3-D globe on the map page."""

    @extend_schema(summary="All stations as [lat, lon, price]", responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        index = get_station_index()
        points = [[round(s.lat, 3), round(s.lon, 3), round(float(s.price), 3)] for s in index.stations]
        response = Response({"count": len(points), "points": points})
        response["Cache-Control"] = "public, max-age=86400"
        return response


def route_map(request):
    """Interactive Leaflet map. The page calls the JSON API with the same query,
    which is served from cache - no extra routing call."""
    return render(request, "planner/map.html")


def _error(code, kind, exc):
    return Response({"error": kind, "detail": str(exc)}, status=code)
