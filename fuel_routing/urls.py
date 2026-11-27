from django.urls import path
from fuel_routing.views import (
    RouteOptimizeAPIView,
    HealthCheckAPIView,
    MapPreviewView,
)

app_name = "fuel_routing"

urlpatterns = [
    path("v1/route/optimize/", RouteOptimizeAPIView.as_view(), name="route-optimize"),
    path("v1/health/", HealthCheckAPIView.as_view(), name="health-check"),
    path("map/", MapPreviewView.as_view(), name="map-preview"),
]
