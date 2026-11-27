from typing import List, Dict, Any, Optional
from rapidfuzz import process, fuzz
from fuel_routing.models import CityLocation

# In-memory cached list of US cities for rapid fuzzy search
_CACHED_CITIES = None
_CACHED_CITY_LOOKUP = {}


def _get_city_candidates() -> List[str]:
    """Load and cache formatted US city strings in memory."""
    global _CACHED_CITIES, _CACHED_CITY_LOOKUP
    if _CACHED_CITIES is None:
        qs = CityLocation.objects.all().order_by("-population")[:15000]
        cities = []
        lookup = {}
        for c in qs:
            key = f"{c.name}, {c.state}"
            cities.append(key)
            if key not in lookup:
                lookup[key] = c
        _CACHED_CITIES = cities
        _CACHED_CITY_LOOKUP = lookup
    return _CACHED_CITIES


def find_location_suggestions(
    query: str,
    limit: int = 3,
    score_cutoff: float = 65.0
) -> List[Dict[str, Any]]:
    """
    Finds likely spelling corrections and matching locations using RapidFuzz.
    Returns structured suggestion dictionaries ready for the API response.
    """
    clean_query = query.strip()
    if not clean_query:
        return []

    candidates = _get_city_candidates()
    if not candidates:
        return []

    # Use WRatio for balanced weighted token and partial matching
    matches = process.extract(
        clean_query,
        candidates,
        scorer=fuzz.WRatio,
        limit=limit,
        score_cutoff=score_cutoff,
    )

    suggestions = []
    seen_names = set()
    for match_text, score, _ in matches:
        city_obj = _CACHED_CITY_LOOKUP.get(match_text)
        if city_obj:
            formatted_name = f"{city_obj.name}, {city_obj.state}, USA"
            if formatted_name not in seen_names:
                seen_names.add(formatted_name)
                suggestions.append(
                    {
                        "name": formatted_name,
                        "latitude": round(city_obj.latitude, 6),
                        "longitude": round(city_obj.longitude, 6),
                        "score": round(score, 1),
                    }
                )

    return suggestions
