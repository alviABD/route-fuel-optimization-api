import pytest
from django.test import TestCase
from fuel_routing.exceptions import FuelOptimizationError
from fuel_routing.services.optimizer_service import FuelOptimizerService
from fuel_routing.services.station_service import RouteStation


class FuelOptimizerTests(TestCase):
    """
    Comprehensive unit tests for the Fuel Optimization Engine.
    Verifies reachability, lookahead cost minimization, policy behaviors, and mathematical invariants.
    """

    def setUp(self):
        self.mpg = 10.0
        self.max_range = 500.0

    def test_destination_reachable_without_stops(self):
        """When total distance <= initial fuel range, 0 stops must be recommended."""
        result = FuelOptimizerService.optimize(
            total_distance_miles=350.0,
            stations=[],
            max_range_miles=500.0,
            mpg=10.0,
            initial_fuel_gallons=50.0,
        )
        self.assertEqual(result.number_of_stops, 0)
        self.assertEqual(result.total_fuel_expenditure_usd, 0.0)
        self.assertEqual(result.total_fuel_purchased_gallons, 0.0)
        self.assertEqual(result.total_fuel_required_gallons, 35.0)

    def test_single_stop_required_and_cost_calculated(self):
        """For a 700-mile route, exactly 1 stop should be selected at the cheapest reachable station."""
        stations = [
            RouteStation(1, 101, "Expensive A", "Exit 20", "City A", "TX", 4.50, 32.0, -96.0, 200.0, 1.0),
            RouteStation(2, 102, "Cheap B", "Exit 40", "City B", "TX", 2.90, 32.0, -95.0, 400.0, 0.5),
        ]
        result = FuelOptimizerService.optimize(
            total_distance_miles=700.0,
            stations=stations,
            max_range_miles=500.0,
            mpg=10.0,
            initial_fuel_gallons=50.0,
        )
        self.assertEqual(result.number_of_stops, 1)
        stop = result.recommended_stops[0]
        self.assertEqual(stop.station_id, 2)
        self.assertEqual(stop.retail_price, 2.90)
        self.assertEqual(stop.route_mile, 400.0)
        # Arrives at 400 mi having burned 40 gal (10 gal left). Distance to dest = 300 mi (needs 30 gal).
        # Must buy 30 - 10 = 20 gal.
        self.assertAlmostEqual(stop.fuel_purchased_gallons, 20.0, places=1)
        self.assertAlmostEqual(stop.purchase_cost_usd, 58.0, places=1)
        self.assertEqual(result.total_fuel_expenditure_usd, 58.0)

    def test_multiple_stops_bypasses_expensive_station(self):
        """Tests a 1,200-mile route with 4 stations, verifying lookahead bypasses expensive stops."""
        stations = [
            RouteStation(1, 101, "Station A", "Exit 30", "City A", "TX", 3.80, 32.0, -96.0, 300.0, 1.0),
            RouteStation(2, 102, "Station B", "Exit 45", "City B", "TX", 3.10, 32.0, -95.0, 450.0, 0.5),
            RouteStation(3, 103, "Station C", "Exit 75", "City C", "TN", 4.00, 35.0, -90.0, 750.0, 2.0),
            RouteStation(4, 104, "Station D", "Exit 90", "City D", "TN", 2.95, 35.0, -88.0, 900.0, 1.5),
        ]
        result = FuelOptimizerService.optimize(
            total_distance_miles=1200.0,
            stations=stations,
            max_range_miles=500.0,
            mpg=10.0,
            initial_fuel_gallons=50.0,
        )
        self.assertEqual(result.number_of_stops, 2)
        # Should stop at Station B (mile 450) and Station D (mile 900)
        stop_ids = [s.station_id for s in result.recommended_stops]
        self.assertEqual(stop_ids, [2, 4])
        # Total fuel required for 1200 miles @ 10 mpg is 120 gallons.
        # With 50 gallons initial fuel, total purchased must equal 70 gallons.
        self.assertAlmostEqual(result.total_fuel_purchased_gallons, 70.0, places=1)

    def test_fuel_starvation_raises_error(self):
        """When station gap exceeds vehicle range (500 miles), raises FuelOptimizationError."""
        stations = [
            RouteStation(1, 101, "Station A", "Exit 10", "City A", "TX", 3.00, 32.0, -96.0, 100.0, 1.0),
            # Gap of 700 miles between Station A (100) and Station B (800)!
            RouteStation(2, 102, "Station B", "Exit 80", "City B", "TX", 3.00, 32.0, -95.0, 800.0, 1.0),
        ]
        with self.assertRaises(FuelOptimizationError) as ctx:
            FuelOptimizerService.optimize(
                total_distance_miles=1000.0,
                stations=stations,
                max_range_miles=500.0,
                mpg=10.0,
                initial_fuel_gallons=50.0,
            )
        self.assertIn("Fuel starvation", str(ctx.exception))

    def test_full_tank_policy_fills_to_capacity(self):
        """Verifies that refuel_policy='full_tank' fills the vehicle tank to 50 gallons at each stop."""
        stations = [
            RouteStation(1, 101, "Station A", "Exit 40", "City A", "TX", 3.00, 32.0, -96.0, 400.0, 1.0),
        ]
        result = FuelOptimizerService.optimize(
            total_distance_miles=700.0,
            stations=stations,
            max_range_miles=500.0,
            mpg=10.0,
            initial_fuel_gallons=50.0,
            policy="full_tank",
        )
        self.assertEqual(result.number_of_stops, 1)
        stop = result.recommended_stops[0]
        # Arrives with 10 gal, fills up to 50 gal (buys 40 gal)
        self.assertAlmostEqual(stop.fuel_purchased_gallons, 40.0, places=1)
        self.assertEqual(stop.fuel_level_on_departure_gallons, 50.0)
        self.assertEqual(stop.range_remaining_miles, 500.0)
