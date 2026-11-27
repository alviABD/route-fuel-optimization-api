from django.contrib import admin
from .models import FuelStation, CityLocation, GeocodeCache


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "state", "retail_price", "opis_id", "latitude", "longitude")
    search_fields = ("name", "city", "state", "address")
    list_filter = ("state", "country")
    ordering = ("retail_price",)


@admin.register(CityLocation)
class CityLocationAdmin(admin.ModelAdmin):
    list_display = ("name", "state", "latitude", "longitude", "population")
    search_fields = ("name", "state")
    list_filter = ("state",)


@admin.register(GeocodeCache)
class GeocodeCacheAdmin(admin.ModelAdmin):
    list_display = ("query", "resolved_name", "latitude", "longitude", "country", "created_at")
    search_fields = ("query", "resolved_name")
