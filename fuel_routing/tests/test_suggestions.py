from django.test import TestCase
from fuel_routing.models import CityLocation
from fuel_routing.services.suggestion_service import find_location_suggestions


class SuggestionServiceTests(TestCase):
    """
    Unit tests for RapidFuzz-powered intelligent typo matching.
    """

    @classmethod
    def setUpTestData(cls):
        CityLocation.objects.create(name="New York", state="NY", latitude=40.7128, longitude=-74.0060, population=8800000)
        CityLocation.objects.create(name="Los Angeles", state="CA", latitude=34.0522, longitude=-118.2437, population=3900000)
        CityLocation.objects.create(name="Chicago", state="IL", latitude=41.8781, longitude=-87.6298, population=2700000)
        CityLocation.objects.create(name="Houston", state="TX", latitude=29.7604, longitude=-95.3698, population=2300000)

    def test_spelling_mistake_new_yrok(self):
        """'New Yrok' should match 'New York, NY, USA' with high confidence score."""
        suggestions = find_location_suggestions("New Yrok", limit=1)
        self.assertGreater(len(suggestions), 0)
        top = suggestions[0]
        self.assertIn("New York", top["name"])
        self.assertGreater(top["score"], 80.0)

    def test_spelling_mistake_los_angles(self):
        """'Los Angles' should match 'Los Angeles, CA, USA'."""
        suggestions = find_location_suggestions("Los Angles", limit=1)
        self.assertGreater(len(suggestions), 0)
        top = suggestions[0]
        self.assertIn("Los Angeles", top["name"])
        self.assertGreater(top["score"], 80.0)

    def test_empty_query_returns_empty_list(self):
        """Empty query returns no suggestions."""
        self.assertEqual(find_location_suggestions(""), [])
