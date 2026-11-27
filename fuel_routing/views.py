import math
from dataclasses import asdict
from django.shortcuts import render
from django.views import View
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from drf_spectacular.utils import extend_schema, OpenApiResponse

from fuel_routing.models import FuelStation
from fuel_routing.serializers import (
    RouteOptimizeRequestSerializer,
    RouteOptimizeResponseSerializer,
    HealthCheckResponseSerializer,
)
from fuel_routing.services.geocoding_service import GeocodingService
from fuel_routing.services.routing_service import RoutingService
from fuel_routing.services.station_service import StationService
from fuel_routing.services.optimizer_service import FuelOptimizerService


def format_duration(hours_float: float) -> str:
    """Formats decimal hours into human-readable duration (e.g., '14 hrs 32 mins')."""
    total_minutes = int(round(hours_float * 60))
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if hours == 0:
        return f"{minutes} mins"
    return f"{hours} hrs {minutes:02d} mins"


class RouteOptimizeAPIView(APIView):
    """
    Primary API endpoint for route calculation, corridor fuel station search,
    and cost-minimizing fuel stop optimization.
    """

    @extend_schema(
        summary="Calculate optimal route and cost-effective fuel stops",
        description=(
            "Accepts a USA start location and destination, computes the highway driving route, "
            "identifies fuel stations along the route corridor, and solves the fuel purchase "
            "optimization problem under vehicle range constraints."
        ),
        request=RouteOptimizeRequestSerializer,
        responses={
            200: OpenApiResponse(
                response=RouteOptimizeResponseSerializer,
                description="Optimal route and fuel stop recommendations calculated successfully.",
            ),
            400: OpenApiResponse(description="Invalid request payload or non-USA location."),
            404: OpenApiResponse(description="Location not found (returns typo suggestions if available)."),
            502: OpenApiResponse(description="External routing service unavailable."),
        },
    )
    def post(self, request, *args, **kwargs):
        serializer = RouteOptimizeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # 1. Geocode Start and Destination (with US boundary check & typo suggestions)
        start_location = GeocodingService.resolve(data["start"], field_name="start")
        dest_location = GeocodingService.resolve(data["destination"], field_name="destination")

        # 2. Calculate Driving Route via OSRM
        route = RoutingService.get_route(
            start_lat=start_location.latitude,
            start_lon=start_location.longitude,
            dest_lat=dest_location.latitude,
            dest_lon=dest_location.longitude,
        )

        # 3. Discover Fuel Stations along Route Corridor
        corridor_radius = data.get("corridor_radius_miles", 10.0)
        stations = StationService.get_stations_along_route(
            coordinates=route.coordinates,
            total_distance_miles=route.distance_miles,
            corridor_radius_miles=corridor_radius,
        )

        # 4. Execute Fuel Optimization Algorithm
        max_range = data.get("max_range_miles", 500.0)
        mpg = data.get("mpg", 10.0)
        initial_fuel = data.get("initial_fuel_gallons")
        policy = data.get("refuel_policy", "optimal")

        optimization_result = FuelOptimizerService.optimize(
            total_distance_miles=route.distance_miles,
            stations=stations,
            max_range_miles=max_range,
            mpg=mpg,
            initial_fuel_gallons=initial_fuel,
            policy=policy,
        )

        # 5. Format Structured Response
        response_payload = {
            "success": True,
            "start": {
                "name": start_location.display_name,
                "latitude": round(start_location.latitude, 6),
                "longitude": round(start_location.longitude, 6),
                "city": start_location.city,
                "state": start_location.state,
                "country": start_location.country,
            },
            "destination": {
                "name": dest_location.display_name,
                "latitude": round(dest_location.latitude, 6),
                "longitude": round(dest_location.longitude, 6),
                "city": dest_location.city,
                "state": dest_location.state,
                "country": dest_location.country,
            },
            "summary": {
                "total_distance_miles": optimization_result.total_distance_miles,
                "estimated_duration_hours": route.duration_hours,
                "estimated_duration_formatted": format_duration(route.duration_hours),
                "total_fuel_required_gallons": optimization_result.total_fuel_required_gallons,
                "total_fuel_purchased_gallons": optimization_result.total_fuel_purchased_gallons,
                "total_fuel_expenditure_usd": optimization_result.total_fuel_expenditure_usd,
                "number_of_stops": optimization_result.number_of_stops,
                "candidate_stations_found_in_corridor": len(stations),
            },
            "recommended_stops": [asdict(stop) for stop in optimization_result.recommended_stops],
            "route_geometry": route.geometry,
            "assumptions": optimization_result.assumptions,
        }

        return Response(response_payload, status=status.HTTP_200_OK)


class HealthCheckAPIView(APIView):
    """
    Health check and diagnostics endpoint verifying database and station data availability.
    """

    @extend_schema(
        summary="Service health and dataset status",
        responses={200: HealthCheckResponseSerializer},
    )
    def get(self, request, *args, **kwargs):
        total_stations = FuelStation.objects.count()
        us_stations = FuelStation.objects.filter(country="US").count()

        return Response(
            {
                "status": "healthy",
                "database": "connected",
                "total_fuel_stations": total_stations,
                "us_fuel_stations": us_stations,
                "version": "1.0.0",
            },
            status=status.HTTP_200_OK,
        )


class MapPreviewView(View):
    """
    Interactive web-based map preview rendering routes and recommended fuel stop pins
    using Leaflet.js and OpenStreetMap tiles for visual demonstration.
    """

    def get(self, request, *args, **kwargs):
        return render(request, "map_preview.html")
