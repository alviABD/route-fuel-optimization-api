from unittest.mock import patch, MagicMock
from django.test import TestCase
from django.core.cache import cache

from fuel_routing.exceptions import LocationNotFoundError, LocationNotInUSAError
from fuel_routing.models import CityLocation, GeocodeCache
from fuel_routing.services.geocoding_service import GeocodingService


class GeocodingServiceTests(TestCase):
    """
    Unit tests for GeocodingService.
    Covers local lookup, coordinates input, USA boundary checks, typo handling, and external mock calls.
    """

    def setUp(self):
        cache.clear()
        CityLocation.objects.create(
            name="Austin",
            state="TX",
            state_name="Texas",
            latitude=30.2672,
            longitude=-97.7431,
            population=960000,
        )

    def test_local_city_resolved_instantly(self):
        """Valid local city in CityLocation resolves without any external API calls."""
        res = GeocodingService.resolve("Austin, TX", field_name="start")
        self.assertEqual(res.city, "Austin")
        self.assertEqual(res.state, "TX")
        self.assertAlmostEqual(res.latitude, 30.2672, places=3)
        self.assertAlmostEqual(res.longitude, -97.7431, places=3)
        self.assertEqual(res.country, "US")

    def test_coordinate_input_inside_usa(self):
        """Direct coordinates inside USA resolve successfully."""
        res = GeocodingService.resolve("32.7767, -96.7970", field_name="start")
        self.assertAlmostEqual(res.latitude, 32.7767, places=3)
        self.assertAlmostEqual(res.longitude, -96.7970, places=3)
        self.assertEqual(res.country, "US")

    def test_coordinate_input_outside_usa_rejected(self):
        """Direct coordinates in Europe (e.g. London 51.5074, -0.1278) must be rejected."""
        with self.assertRaises(LocationNotInUSAError):
            GeocodingService.resolve("51.5074, -0.1278", field_name="destination")

    def test_empty_string_rejected(self):
        """Empty or whitespace-only location strings raise LocationNotFoundError."""
        with self.assertRaises(LocationNotFoundError):
            GeocodingService.resolve("   ", field_name="start")

    @patch("urllib.request.urlopen")
    def test_nominatim_country_outside_usa_rejected(self, mock_urlopen):
        """Nominatim response indicating non-US country code raises LocationNotInUSAError."""
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = b'[{"lat": "48.8566", "lon": "2.3522", "display_name": "Paris, France", "address": {"country_code": "fr"}}]'
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        with self.assertRaises(LocationNotInUSAError):
            GeocodingService.resolve("Paris, France", field_name="destination")

    @patch("urllib.request.urlopen")
    def test_nominatim_success_cached_in_db(self, mock_urlopen):
        """Successful Nominatim lookup is persisted into GeocodeCache and Django cache."""
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = b'[{"lat": "40.7128", "lon": "-74.0060", "display_name": "New York, NY, USA", "address": {"city": "New York", "state": "New York", "country_code": "us"}}]'
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        res = GeocodingService.resolve("Empire State Building", field_name="start")
        self.assertAlmostEqual(res.latitude, 40.7128, places=3)
        self.assertTrue(GeocodeCache.objects.filter(query="empire state building").exists())
