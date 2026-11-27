from rest_framework import serializers


class RouteOptimizeRequestSerializer(serializers.Serializer):
    """
    Input serializer for route calculation and fuel stop optimization.
    """
    start = serializers.CharField(
        max_length=255,
        required=True,
        help_text="Starting city, address, or lat,lon coordinates within the USA (e.g. 'New York, NY').",
    )
    destination = serializers.CharField(
        max_length=255,
        required=True,
        help_text="Destination city, address, or lat,lon coordinates within the USA (e.g. 'Los Angeles, CA').",
    )
    max_range_miles = serializers.FloatField(
        required=False,
        default=500.0,
        min_value=50.0,
        max_value=2000.0,
        help_text="Maximum vehicle range in miles on a full fuel tank (default: 500.0 miles).",
    )
    mpg = serializers.FloatField(
        required=False,
        default=10.0,
        min_value=1.0,
        max_value=100.0,
        help_text="Vehicle fuel economy in miles per gallon (default: 10.0 MPG).",
    )
    initial_fuel_gallons = serializers.FloatField(
        required=False,
        default=None,
        allow_null=True,
        min_value=0.0,
        help_text="Initial fuel in the vehicle tank at departure in gallons (default: full tank).",
    )
    corridor_radius_miles = serializers.FloatField(
        required=False,
        default=10.0,
        min_value=1.0,
        max_value=50.0,
        help_text="Maximum lateral search distance from the highway route to consider fuel stations (default: 10.0 miles).",
    )
    refuel_policy = serializers.ChoiceField(
        choices=["optimal", "full_tank"],
        default="optimal",
        required=False,
        help_text="Refueling strategy: 'optimal' (variable lookahead cost minimization) or 'full_tank' (fill to capacity at each stop).",
    )

    def validate_start(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("Starting location cannot be empty or blank.")
        return val

    def validate_destination(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("Destination location cannot be empty or blank.")
        return val

    def validate(self, attrs):
        start = attrs.get("start", "").strip()
        dest = attrs.get("destination", "").strip()
        if start.lower() == dest.lower():
            raise serializers.ValidationError(
                {"destination": "The destination cannot be identical to the starting location."}
            )
        return attrs


class LocationPointSerializer(serializers.Serializer):
    name = serializers.CharField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    city = serializers.CharField(allow_blank=True)
    state = serializers.CharField(allow_blank=True)
    country = serializers.CharField()


class FuelStopSerializer(serializers.Serializer):
    stop_number = serializers.IntegerField()
    station_id = serializers.IntegerField()
    opis_id = serializers.IntegerField()
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    retail_price = serializers.FloatField(help_text="Retail fuel price per gallon (USD)")
    route_mile = serializers.FloatField(help_text="Cumulative mile marker along the route")
    distance_from_previous_stop_miles = serializers.FloatField()
    fuel_level_on_arrival_gallons = serializers.FloatField()
    fuel_purchased_gallons = serializers.FloatField()
    purchase_cost_usd = serializers.FloatField()
    fuel_level_on_departure_gallons = serializers.FloatField()
    range_remaining_miles = serializers.FloatField()


class RouteSummarySerializer(serializers.Serializer):
    total_distance_miles = serializers.FloatField()
    estimated_duration_hours = serializers.FloatField()
    estimated_duration_formatted = serializers.CharField()
    total_fuel_required_gallons = serializers.FloatField()
    total_fuel_purchased_gallons = serializers.FloatField()
    total_fuel_expenditure_usd = serializers.FloatField()
    number_of_stops = serializers.IntegerField()


class RouteOptimizeResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField(default=True)
    start = LocationPointSerializer()
    destination = LocationPointSerializer()
    summary = RouteSummarySerializer()
    recommended_stops = FuelStopSerializer(many=True)
    route_geometry = serializers.DictField(help_text="GeoJSON LineString containing full route coordinates")
    assumptions = serializers.DictField()


class HealthCheckResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    database = serializers.CharField()
    total_fuel_stations = serializers.IntegerField()
    us_fuel_stations = serializers.IntegerField()
    version = serializers.CharField()

