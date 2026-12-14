from django.urls import path

from . import views

urlpatterns = [
    path("api/v1/route/", views.RoutePlanView.as_view(), name="route-plan"),
    path("api/v1/health/", views.HealthView.as_view(), name="health"),
    path("api/v1/stations/points/", views.StationPointsView.as_view(), name="station-points"),
    path("map/", views.route_map, name="route-map"),
]
