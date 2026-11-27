import hashlib
import logging
import re
import urllib.parse
import urllib.request
import json
from dataclasses import dataclass
from typing import Optional, Tuple
from django.conf import settings
from django.core.cache import cache

from fuel_routing.models import CityLocation, GeocodeCache
from fuel_routing.exceptions import (
    LocationNotFoundError,
    LocationNotInUSAError,
)
from fuel_routing.services.suggestion_service import find_location_suggestions

logger = logging.getLogger(__name__)

# Bounding box for Continental US, Alaska, Hawaii, and territories
US_LAT_MIN, US_LAT_MAX = 18.0, 72.0
US_LON_MIN, US_LON_MAX = -179.0, -65.0


@dataclass
class ResolvedLocation:
    query: str
    display_name: str
    latitude: float
    longitude: float
    city: str
    state: str
    country: str = "US"


def is_within_usa(lat: float, lon: float) -> bool:
    """Checks whether the coordinates fall within the general United States boundaries."""
    return US_LAT_MIN <= lat <= US_LAT_MAX and US_LON_MIN <= lon <= US_LON_MAX


class GeocodingService:
    """
    High-performance, multi-tiered geocoding service.
    Tier 1: In-memory Django cache
    Tier 2: Local SQLite CityLocation & GeocodeCache tables (0ms, 0 external calls)
    Tier 3: Online OpenStreetMap Nominatim with strict US filtering and fallback suggestion generation
    """

    @classmethod
    def resolve(cls, query: str, field_name: str = "location") -> ResolvedLocation:
        clean_query = query.strip()
        if not clean_query:
            raise LocationNotFoundError(
                message=f"The {field_name} location cannot be empty.",
                field=field_name,
            )

        # Check if coordinates were passed directly: "lat, lng"
        coord_match = re.match(r"^([-+]?\d{1,3}\.\d+)\s*,\s*([-+]?\d{1,3}\.\d+)$", clean_query)
        if coord_match:
            lat = float(coord_match.group(1))
            lon = float(coord_match.group(2))
            if not is_within_usa(lat, lon):
                raise LocationNotInUSAError(
                    message=f"The provided coordinates for {field_name} ({lat}, {lon}) are outside the United States.",
                    field=field_name,
                )
            return ResolvedLocation(
                query=clean_query,
                display_name=f"{lat:.4f}, {lon:.4f}",
                latitude=lat,
                longitude=lon,
                city="",
                state="",
                country="US",
            )

        cache_key = f"geocode:{hashlib.sha256(clean_query.lower().encode('utf-8')).hexdigest()}"
        cached = cache.get(cache_key)
        if cached:
            return cached

        # Check DB persistent cache
        db_cached = GeocodeCache.objects.filter(query__iexact=clean_query).first()
        if db_cached:
            if not db_cached.is_us:
                raise LocationNotInUSAError(
                    message=f"The location '{clean_query}' is outside the United States.",
                    field=field_name,
                )
            res = ResolvedLocation(
                query=clean_query,
                display_name=db_cached.resolved_name,
                latitude=db_cached.latitude,
                longitude=db_cached.longitude,
                city="",
                state="",
                country=db_cached.country,
            )
            cache.set(cache_key, res, timeout=86400)
            return res

        # Check local CityLocation directory
        local_city = cls._search_local_city(clean_query)
        if local_city:
            res = ResolvedLocation(
                query=clean_query,
                display_name=f"{local_city.name}, {local_city.state}, USA",
                latitude=local_city.latitude,
                longitude=local_city.longitude,
                city=local_city.name,
                state=local_city.state,
                country="US",
            )
            # Save in GeocodeCache for next time
            GeocodeCache.objects.update_or_create(
                query=clean_query.lower(),
                defaults={
                    "resolved_name": res.display_name,
                    "latitude": res.latitude,
                    "longitude": res.longitude,
                    "country": "US",
                    "is_us": True,
                },
            )
            cache.set(cache_key, res, timeout=86400)
            return res

        # Fallback to External Geocoding (Nominatim)
        res = cls._geocode_nominatim(clean_query, field_name)
        if res:
            cache.set(cache_key, res, timeout=86400)
            return res

        # Location not found - provide intelligent suggestions
        suggestions = find_location_suggestions(clean_query, limit=3)
        raise LocationNotFoundError(
            message=f"We could not find the requested {field_name} location: '{clean_query}'.",
            field=field_name,
            suggestions=suggestions,
        )

    @classmethod
    def _search_local_city(cls, query: str) -> Optional[CityLocation]:
        """Matches against local database of US cities."""
        # Check 'City, State' format: e.g. "Dallas, TX"
        parts = [p.strip() for p in query.split(",")]
        if len(parts) == 2:
            city_name = parts[0]
            state_code = parts[1].upper()
            if len(state_code) == 2:
                city = CityLocation.objects.filter(
                    name__iexact=city_name,
                    state__iexact=state_code,
                ).first()
                if city:
                    return city

        # Check single city name: e.g. "Chicago"
        if len(parts) == 1:
            city = CityLocation.objects.filter(name__iexact=query).order_by("-population").first()
            if city:
                return city

        return None

    @classmethod
    def _geocode_nominatim(cls, query: str, field_name: str) -> Optional[ResolvedLocation]:
        """Queries OpenStreetMap Nominatim with strict US bounds."""
        base_url = getattr(settings, "NOMINATIM_BASE_URL", "https://nominatim.openstreetmap.org")
        user_agent = getattr(settings, "GEOCODING_USER_AGENT", "RouteFuelBackend/1.0")

        params = {
            "q": query,
            "format": "json",
            "addressdetails": "1",
            "countrycodes": "us",
            "limit": "1",
        }
        url = f"{base_url}/search?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": user_agent,
                "Accept-Language": "en-US,en;q=0.9",
            },
        )

        try:
            with urllib.request.urlopen(req, timeout=5.0) as response:
                if response.status != 200:
                    logger.warning("Nominatim returned status %s for query '%s'", response.status, query)
                    return None
                data = json.loads(response.read().decode("utf-8"))
                if not data:
                    return None

                item = data[0]
                lat = float(item["lat"])
                lon = float(item["lon"])
                addr = item.get("address", {})
                country_code = addr.get("country_code", "").lower()

                if country_code and country_code != "us":
                    GeocodeCache.objects.update_or_create(
                        query=query.lower(),
                        defaults={
                            "resolved_name": item.get("display_name", query),
                            "latitude": lat,
                            "longitude": lon,
                            "country": country_code.upper(),
                            "is_us": False,
                        },
                    )
                    raise LocationNotInUSAError(
                        message=f"The location '{query}' is located in '{country_code.upper()}', outside the United States.",
                        field=field_name,
                    )

                if not is_within_usa(lat, lon):
                    raise LocationNotInUSAError(
                        message=f"The resolved coordinates for '{query}' are outside the United States.",
                        field=field_name,
                    )

                display_name = item.get("display_name", query)
                city = addr.get("city") or addr.get("town") or addr.get("village") or ""
                state = addr.get("state") or ""

                GeocodeCache.objects.update_or_create(
                    query=query.lower(),
                    defaults={
                        "resolved_name": display_name,
                        "latitude": lat,
                        "longitude": lon,
                        "country": "US",
                        "is_us": True,
                    },
                )

                return ResolvedLocation(
                    query=query,
                    display_name=display_name,
                    latitude=lat,
                    longitude=lon,
                    city=city,
                    state=state,
                    country="US",
                )
        except LocationNotInUSAError:
            raise
        except Exception as e:
            logger.warning("Nominatim geocoding error for '%s': %s", query, e)
            return None
