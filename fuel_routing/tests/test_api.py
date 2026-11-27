import json
from decimal import Decimal
from unittest.mock import patch, MagicMock
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework import status

from fuel_routing.models import CityLocation, FuelStation


class RouteOptimizeAPITests(TestCase):
    """
    End-to-end integration tests for the Route & Fuel Optimization API endpoints.
    """

    def setUp(self):
        self.client = APIClient()
        self.url = reverse("fuel_routing:route-optimize")
        self.health_url = reverse("fuel_routing:health-check")
        self.map_url = reverse("fuel_routing:map-preview")

        # Seed local cities
        CityLocation.objects.create(name="New York", state="NY", latitude=40.7128, longitude=-74.0060, population=8800000)
        CityLocation.objects.create(name="Chicago", state="IL", latitude=41.8781, longitude=-87.6298, population=2700000)
        CityLocation.objects.create(name="Los Angeles", state="CA", latitude=34.0522, longitude=-118.2437, population=3900000)

        # Seed station near midpoint (Youngstown, OH / I-80)
        FuelStation.objects.create(
            opis_id=10,
            name="Midway Travel Plaza",
            address="I-80 Exit 220",
            city="Youngstown",
            state="OH",
            retail_price=Decimal("3.15"),
            latitude=41.1000,
            longitude=-80.8000,
            country="US",
        )

    @patch("fuel_routing.services.routing_service.RoutingService.get_route")
    def test_successful_route_optimization(self, mock_get_route):
        """Valid request returns 200 OK with full contract structure."""
        from fuel_routing.services.routing_service import RouteResult
        mock_get_route.return_value = RouteResult(
            distance_miles=800.0,
            duration_hours=13.5,
            duration_seconds=48600.0,
            coordinates=[[-74.0060, 40.7128], [-80.8000, 41.1000], [-87.6298, 41.8781]],
            geometry={"type": "LineString", "coordinates": [[-74.0060, 40.7128], [-80.8000, 41.1000], [-87.6298, 41.8781]]},
        )

        payload = {
            "start": "New York, NY",
            "destination": "Chicago, IL",
            "max_range_miles": 500.0,
            "mpg": 10.0,
        }
        response = self.client.post(self.url, data=payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        res_data = response.json()

        self.assertTrue(res_data["success"])
        self.assertIn("start", res_data)
        self.assertIn("destination", res_data)
        self.assertIn("summary", res_data)
        self.assertIn("recommended_stops", res_data)
        self.assertIn("route_geometry", res_data)
        self.assertIn("assumptions", res_data)

        summary = res_data["summary"]
        self.assertEqual(summary["total_distance_miles"], 800.0)
        self.assertEqual(summary["total_fuel_required_gallons"], 80.0)
        self.assertEqual(summary["number_of_stops"], 1)

    def test_missing_start_returns_400(self):
        """Missing start field returns 400 Bad Request."""
        payload = {"destination": "Chicago, IL"}
        response = self.client.post(self.url, data=payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        res_data = response.json()
        self.assertFalse(res_data["success"])
        self.assertEqual(res_data["error"]["code"], "VALIDATION_ERROR")

    def test_identical_start_and_destination_returns_400(self):
        """Start and destination being identical returns 400."""
        payload = {"start": "Chicago, IL", "destination": "Chicago, IL"}
        response = self.client.post(self.url, data=payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        res_data = response.json()
        self.assertFalse(res_data["success"])
        self.assertIn("identical", res_data["error"]["message"].lower())

    def test_spelled_wrong_location_returns_suggestions(self):
        """Misspelled location returns 404 with LOCATION_NOT_FOUND and suggestion list."""
        payload = {"start": "New Yrok", "destination": "Chicago, IL"}
        response = self.client.post(self.url, data=payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        res_data = response.json()
        self.assertFalse(res_data["success"])
        self.assertEqual(res_data["error"]["code"], "LOCATION_NOT_FOUND")
        self.assertIn("suggestions", res_data["error"])
        self.assertGreater(len(res_data["error"]["suggestions"]), 0)
        self.assertIn("New York", res_data["error"]["suggestions"][0]["name"])

    def test_health_check_endpoint(self):
        """Health check endpoint returns healthy status and station counts."""
        response = self.client.get(self.health_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        res_data = response.json()
        self.assertEqual(res_data["status"], "healthy")
        self.assertEqual(res_data["database"], "connected")
        self.assertGreaterEqual(res_data["total_fuel_stations"], 1)

    def test_map_preview_endpoint(self):
        """Map preview returns HTTP 200 and renders HTML template."""
        response = self.client.get(self.map_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertContains(response, "Route & Fuel Optimization Engine")
        self.assertContains(response, "leaflet.js")
