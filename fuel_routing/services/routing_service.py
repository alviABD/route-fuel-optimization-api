import hashlib
import json
import logging
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import List, Dict, Any, Tuple
from django.conf import settings
from django.core.cache import cache

from fuel_routing.exceptions import (
    RoutingServiceError,
    NoRouteFoundError,
    IdenticalLocationsError,
)

logger = logging.getLogger(__name__)

METERS_TO_MILES = 0.000621371


@dataclass
class RouteResult:
    distance_miles: float
    duration_hours: float
    duration_seconds: float
    coordinates: List[List[float]]  # List of [lon, lat]
    geometry: Dict[str, Any]  # GeoJSON LineString


class RoutingService:
    """
    Communicates with OSRM (Open Source Routing Machine) to retrieve driving route,
    distance, estimated duration, and GeoJSON geometry.
    Incorporates hashing and caching to minimize external API calls.
    """

    @classmethod
    def get_route(
        cls,
        start_lat: float,
        start_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> RouteResult:
        # Check identical locations (tolerance ~100 meters / ~0.001 degrees)
        if abs(start_lat - dest_lat) < 0.001 and abs(start_lon - dest_lon) < 0.001:
            raise IdenticalLocationsError(
                "The starting location and destination coordinates are virtually identical."
            )

        cache_key = f"osrm_route:{hashlib.sha256(f'{start_lat:.4f},{start_lon:.4f}:{dest_lat:.4f},{dest_lon:.4f}'.encode()).hexdigest()}"
        cached = cache.get(cache_key)
        if cached:
            return cached

        base_url = getattr(settings, "OSRM_BASE_URL", "https://router.project-osrm.org")
        url = (
            f"{base_url}/route/v1/driving/"
            f"{start_lon:.6f},{start_lat:.6f};{dest_lon:.6f},{dest_lat:.6f}"
            f"?overview=full&geometries=geojson"
        )

        user_agent = getattr(settings, "GEOCODING_USER_AGENT", "RouteFuelBackend/1.0")
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": user_agent,
                "Accept": "application/json",
            },
        )

        try:
            with urllib.request.urlopen(req, timeout=15.0) as response:
                if response.status != 200:
                    raise RoutingServiceError(
                        f"Routing service returned HTTP status {response.status}."
                    )
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError) as e:
            logger.error("OSRM connection failed: %s", e)
            raise RoutingServiceError(
                "The routing engine is currently unavailable. Please verify connection or retry."
            )
        except Exception as e:
            if isinstance(e, (RoutingServiceError, NoRouteFoundError, IdenticalLocationsError)):
                raise
            logger.error("Unexpected error in routing service: %s", e)
            raise RoutingServiceError(f"Error calculating driving route: {str(e)}")

        code = data.get("code")
        if code != "Ok" or not data.get("routes"):
            raise NoRouteFoundError(
                f"No driving route found between the specified coordinates ({code})."
            )

        primary_route = data["routes"][0]
        distance_meters = float(primary_route.get("distance", 0.0))
        duration_seconds = float(primary_route.get("duration", 0.0))
        geometry = primary_route.get("geometry", {})
        coordinates = geometry.get("coordinates", [])

        if not coordinates or distance_meters <= 0:
            raise NoRouteFoundError("Invalid route geometry returned by routing service.")

        result = RouteResult(
            distance_miles=round(distance_meters * METERS_TO_MILES, 2),
            duration_hours=round(duration_seconds / 3600.0, 2),
            duration_seconds=round(duration_seconds, 1),
            coordinates=coordinates,
            geometry=geometry,
        )

        # Cache for 24 hours
        cache.set(cache_key, result, timeout=86400)
        return result
