from rest_framework import serializers


class RouteQuerySerializer(serializers.Serializer):
    """Query parameters for GET /api/v1/route/."""

    start = serializers.CharField(help_text="'City, ST' or 'lat,lon', e.g. 'Dallas, TX'")
    finish = serializers.CharField(help_text="'City, ST' or 'lat,lon', e.g. 'Chicago, IL'")
    start_tank = serializers.ChoiceField(
        choices=["empty", "full"],
        default="empty",
        help_text="empty: buy all fuel on the way (default). full: leave with a full tank.",
    )
    stop_penalty = serializers.FloatField(
        min_value=0,
        max_value=100,
        default=10.0,
        help_text="Dollars added per stop when choosing stops (0 = cheapest fuel, any number of stops).",
    )
