from django.db import models


class FuelStation(models.Model):
    """
    Represents an authoritative fuel station loaded from the OPIS dataset.
    Equipped with composite spatial coordinates, price per gallon, and highway metadata.
    """
    opis_id = models.IntegerField(db_index=True, help_text="OPIS Truckstop ID")
    name = models.CharField(max_length=255, help_text="Truckstop Name")
    address = models.CharField(max_length=255, help_text="Highway/Street Address")
    city = models.CharField(max_length=128, db_index=True)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.IntegerField(null=True, blank=True)
    retail_price = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        db_index=True,
        help_text="Retail fuel price per gallon (USD)"
    )
    latitude = models.FloatField(db_index=True)
    longitude = models.FloatField(db_index=True)
    country = models.CharField(max_length=2, default="US", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["retail_price"]
        indexes = [
            models.Index(fields=["latitude", "longitude"]),
            models.Index(fields=["state", "city"]),
            models.Index(fields=["country", "retail_price"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state}) - ${self.retail_price}/gal"


class CityLocation(models.Model):
    """
    Directory of US cities and populated places used for instant offline geocoding,
    boundary validation, and rapid typo fuzzy matching.
    """
    name = models.CharField(max_length=128, db_index=True)
    state = models.CharField(max_length=2, db_index=True)
    state_name = models.CharField(max_length=64, blank=True)
    latitude = models.FloatField()
    longitude = models.FloatField()
    population = models.IntegerField(default=0)

    class Meta:
        ordering = ["-population", "name"]
        indexes = [
            models.Index(fields=["name", "state"]),
        ]

    def __str__(self):
        return f"{self.name}, {self.state}"


class GeocodeCache(models.Model):
    """
    Persistent cache for geocoded queries to eliminate redundant external geocoding requests.
    """
    query = models.CharField(max_length=255, unique=True, db_index=True)
    resolved_name = models.CharField(max_length=255)
    latitude = models.FloatField()
    longitude = models.FloatField()
    country = models.CharField(max_length=2, default="US")
    is_us = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.query} -> {self.resolved_name} ({self.latitude}, {self.longitude})"
