from django.test import TestCase
from decimal import Decimal
from fuel_routing.models import FuelStation
from fuel_routing.services.station_service import StationService


class StationCorridorTests(TestCase):
    """
    Unit tests for StationService corridor search and projection.
    """

    def setUp(self):
        # Station along I-35 in Texas between Dallas and Austin (near Waco, TX)
        FuelStation.objects.create(
            opis_id=1,
            name="Waco Travel Plaza",
            address="I-35 Exit 335",
            city="Waco",
            state="TX",
            retail_price=Decimal("2.95"),
            latitude=31.5493,
            longitude=-97.1467,
            country="US",
        )
        # Station far away in Miami, FL (should never be in Texas corridor)
        FuelStation.objects.create(
            opis_id=2,
            name="Miami Fuel Stop",
            address="US-1",
            city="Miami",
            state="FL",
            retail_price=Decimal("3.50"),
            latitude=25.7617,
            longitude=-80.1918,
            country="US",
        )

    def test_corridor_includes_nearby_station_and_excludes_distant_station(self):
        """Station within 10 miles of highway polyline is included; distant station is excluded."""
        # Simulated route from Dallas (32.7767, -96.7970) to Austin (30.2672, -97.7431) passing through Waco
        coords = [
            [-96.7970, 32.7767],
            [-97.1467, 31.5493],  # Passes right by Waco
            [-97.7431, 30.2672],
        ]
        stations = StationService.get_stations_along_route(
            coordinates=coords,
            total_distance_miles=195.0,
            corridor_radius_miles=10.0,
        )
        self.assertEqual(len(stations), 1)
        st = stations[0]
        self.assertEqual(st.name, "Waco Travel Plaza")
        self.assertLess(st.corridor_distance_miles, 5.0)
        self.assertGreater(st.route_mile, 50.0)
        self.assertLess(st.route_mile, 150.0)
