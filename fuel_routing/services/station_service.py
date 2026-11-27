import math
from dataclasses import dataclass
from typing import List, Tuple, Dict, Set
from fuel_routing.models import FuelStation

EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Computes great-circle distance between two decimal degree points in miles."""
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def point_to_segment(
    p_lat: float, p_lon: float,
    a_lat: float, a_lon: float,
    b_lat: float, b_lon: float
) -> Tuple[float, float]:
    """
    Computes minimum distance from point P to segment AB and the fractional projection parameter t in [0, 1].
    Uses equirectangular projection for fast sub-millisecond local calculation.
    """
    mean_lat_rad = math.radians((a_lat + b_lat) / 2.0)
    cos_lat = math.cos(mean_lat_rad)

    # Convert to approximate miles relative to point A
    dx = math.radians(b_lon - a_lon) * cos_lat * EARTH_RADIUS_MILES
    dy = math.radians(b_lat - a_lat) * EARTH_RADIUS_MILES
    seg_len_sq = dx * dx + dy * dy

    if seg_len_sq <= 1e-6:
        return haversine_miles(p_lat, p_lon, a_lat, a_lon), 0.0

    px = math.radians(p_lon - a_lon) * cos_lat * EARTH_RADIUS_MILES
    py = math.radians(p_lat - a_lat) * EARTH_RADIUS_MILES

    t = max(0.0, min(1.0, (px * dx + py * dy) / seg_len_sq))

    proj_lat = a_lat + t * (b_lat - a_lat)
    proj_lon = a_lon + t * (b_lon - a_lon)
    dist = haversine_miles(p_lat, p_lon, proj_lat, proj_lon)
    return dist, t


@dataclass
class RouteStation:
    station_id: int
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    retail_price: float
    latitude: float
    longitude: float
    route_mile: float
    corridor_distance_miles: float


class StationService:
    """
    Discovers and projects authoritative fuel stations along a route corridor.
    Combines indexed bounding-box database filtering with spatial line-projection
    and O(1) spatial grid hashing for sub-second performance across continental routes.
    """

    @classmethod
    def get_stations_along_route(
        cls,
        coordinates: List[List[float]],  # List of [lon, lat]
        total_distance_miles: float,
        corridor_radius_miles: float = 10.0,
    ) -> List[RouteStation]:
        if len(coordinates) < 2:
            return []

        # 1. Simplify polyline for fast corridor calculation (~1 mile spacing)
        simplified = [coordinates[0]]
        last_pt = coordinates[0]
        for pt in coordinates[1:-1]:
            d_deg = abs(pt[1] - last_pt[1]) + abs(pt[0] - last_pt[0]) * 0.75
            if d_deg >= 0.015:
                simplified.append(pt)
                last_pt = pt
        simplified.append(coordinates[-1])

        # 2. Compute cumulative distance at each vertex of simplified route
        n_pts = len(simplified)
        cum_dist = [0.0] * n_pts
        seg_lengths = [0.0] * (n_pts - 1)

        for i in range(1, n_pts):
            p0 = simplified[i - 1]
            p1 = simplified[i]
            d = haversine_miles(p0[1], p0[0], p1[1], p1[0])
            seg_lengths[i - 1] = d
            cum_dist[i] = cum_dist[i - 1] + d

        scale_factor = total_distance_miles / cum_dist[-1] if cum_dist[-1] > 0 else 1.0

        # 3. Calculate spatial bounding box with corridor buffer
        lats = [pt[1] for pt in simplified]
        lons = [pt[0] for pt in simplified]

        lat_buffer = corridor_radius_miles / 69.0
        avg_lat = sum(lats) / len(lats)
        cos_avg_lat = max(0.2, math.cos(math.radians(avg_lat)))
        lon_buffer = corridor_radius_miles / (69.0 * cos_avg_lat)

        min_lat = min(lats) - lat_buffer
        max_lat = max(lats) + lat_buffer
        min_lon = min(lons) - lon_buffer
        max_lon = max(lons) + lon_buffer

        # 4. Build 2D Spatial Grid Index of Route Segments (~20 mile cells)
        cell_size = 0.35  # degrees
        grid: Dict[Tuple[int, int], List[int]] = {}

        for i in range(n_pts - 1):
            a_lon, a_lat = simplified[i]
            b_lon, b_lat = simplified[i + 1]

            min_cx = int(math.floor((min(a_lon, b_lon) - lon_buffer) / cell_size))
            max_cx = int(math.floor((max(a_lon, b_lon) + lon_buffer) / cell_size))
            min_cy = int(math.floor((min(a_lat, b_lat) - lat_buffer) / cell_size))
            max_cy = int(math.floor((max(a_lat, b_lat) + lat_buffer) / cell_size))

            for cx in range(min_cx, max_cx + 1):
                for cy in range(min_cy, max_cy + 1):
                    key = (cx, cy)
                    if key not in grid:
                        grid[key] = []
                    grid[key].append(i)

        # 5. Fast SQLite indexed query for bounding box
        candidates = FuelStation.objects.filter(
            country="US",
            latitude__gte=min_lat,
            latitude__lte=max_lat,
            longitude__gte=min_lon,
            longitude__lte=max_lon,
        ).only(
            "id", "opis_id", "name", "address", "city", "state",
            "retail_price", "latitude", "longitude"
        )

        # 6. Grid-accelerated corridor projection
        route_stations: List[RouteStation] = []

        for st in candidates:
            st_cx = int(math.floor(st.longitude / cell_size))
            st_cy = int(math.floor(st.latitude / cell_size))

            # Fast O(1) filter: only test segments belonging to this spatial bin
            candidate_segs = grid.get((st_cx, st_cy))
            if not candidate_segs:
                continue

            best_dist = float("inf")
            best_route_mile = 0.0

            # Only iterate over segments in the station's grid cell!
            # Use set to avoid redundant checks if a segment spanned multiple cell bins
            checked_segs = set()
            for seg_idx in candidate_segs:
                if seg_idx in checked_segs:
                    continue
                checked_segs.add(seg_idx)

                a_lon, a_lat = simplified[seg_idx]
                b_lon, b_lat = simplified[seg_idx + 1]

                dist, t = point_to_segment(
                    st.latitude, st.longitude,
                    a_lat, a_lon,
                    b_lat, b_lon,
                )

                if dist < best_dist:
                    best_dist = dist
                    best_route_mile = (cum_dist[seg_idx] + t * seg_lengths[seg_idx]) * scale_factor

            if best_dist <= corridor_radius_miles and 0.0 <= best_route_mile <= total_distance_miles:
                route_stations.append(
                    RouteStation(
                        station_id=st.id,
                        opis_id=st.opis_id,
                        name=st.name,
                        address=st.address,
                        city=st.city,
                        state=st.state,
                        retail_price=float(st.retail_price),
                        latitude=st.latitude,
                        longitude=st.longitude,
                        route_mile=round(best_route_mile, 2),
                        corridor_distance_miles=round(best_dist, 2),
                    )
                )

        # Sort candidate stations by route mile marker
        route_stations.sort(key=lambda s: s.route_mile)
        return route_stations
