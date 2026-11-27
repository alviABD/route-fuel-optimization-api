from django.contrib import admin
from django.urls import path, include
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from fuel_routing.views import MapPreviewView

urlpatterns = [
    path("admin/", admin.site.urls),
    # API endpoints
    path("api/", include("fuel_routing.urls", namespace="fuel_routing")),
    # Root interactive map visualization preview
    path("", MapPreviewView.as_view(), name="home-map"),
    path("map/", MapPreviewView.as_view(), name="map-preview"),
    # OpenAPI / Swagger Documentation
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
]
