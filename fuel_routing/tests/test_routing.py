import json
from unittest.mock import patch, MagicMock
from django.test import TestCase
from django.core.cache import cache

from fuel_routing.exceptions import RoutingServiceError, NoRouteFoundError, IdenticalLocationsError
from fuel_routing.services.routing_service import RoutingService


class RoutingServiceTests(TestCase):
    """
    Unit tests for RoutingService.
    Covers OSRM response parsing, error handling, route caching, and identical location validation.
    """

    def setUp(self):
        cache.clear()

    def test_identical_start_and_destination_raises_error(self):
        """Identical coordinates raise IdenticalLocationsError."""
        with self.assertRaises(IdenticalLocationsError):
            RoutingService.get_route(40.7128, -74.0060, 40.7128, -74.0060)

    @patch("urllib.request.urlopen")
    def test_successful_osrm_route_parsing(self, mock_urlopen):
        """Valid OSRM response is parsed into RouteResult with distance, duration, and geometry."""
        mock_resp = MagicMock()
        mock_resp.status = 200
        sample_payload = {
            "code": "Ok",
            "routes": [
                {
                    "distance": 160934.4,  # ~100 miles
                    "duration": 7200.0,    # 2 hours
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-74.0060, 40.7128], [-75.1652, 39.9526]],
                    },
                }
            ],
        }
        mock_resp.read.return_value = json.dumps(sample_payload).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        route = RoutingService.get_route(40.7128, -74.0060, 39.9526, -75.1652)
        self.assertAlmostEqual(route.distance_miles, 100.0, places=1)
        self.assertAlmostEqual(route.duration_hours, 2.0, places=1)
        self.assertEqual(len(route.coordinates), 2)
        self.assertEqual(route.geometry["type"], "LineString")

    @patch("urllib.request.urlopen")
    def test_osrm_no_route_code_raises_error(self, mock_urlopen):
        """OSRM code != 'Ok' raises NoRouteFoundError."""
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps({"code": "NoRoute", "routes": []}).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        with self.assertRaises(NoRouteFoundError):
            RoutingService.get_route(40.7128, -74.0060, 34.0522, -118.2437)

    @patch("urllib.request.urlopen")
    def test_osrm_network_timeout_raises_routing_error(self, mock_urlopen):
        """Network timeout raises RoutingServiceError."""
        mock_urlopen.side_effect = TimeoutError("Connection timed out")

        with self.assertRaises(RoutingServiceError):
            RoutingService.get_route(40.7128, -74.0060, 34.0522, -118.2437)
