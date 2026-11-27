from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework import status
import logging

logger = logging.getLogger(__name__)


class RouteFuelBaseException(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "BAD_REQUEST"
    default_detail = "An error occurred during request processing."

    def __init__(self, message=None, code=None, field=None, suggestions=None, status_code=None):
        if status_code:
            self.status_code = status_code
        self.code = code or self.default_code
        self.message = message or self.default_detail
        self.field = field
        self.suggestions = suggestions or []
        super().__init__(self.message)


class LocationNotFoundError(RouteFuelBaseException):
    status_code = status.HTTP_404_NOT_FOUND
    default_code = "LOCATION_NOT_FOUND"
    default_detail = "The requested location could not be found."


class LocationNotInUSAError(RouteFuelBaseException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "LOCATION_NOT_IN_USA"
    default_detail = "The location must be within the United States."


class IdenticalLocationsError(RouteFuelBaseException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "IDENTICAL_LOCATIONS"
    default_detail = "The start location and destination cannot be identical."


class RoutingServiceError(RouteFuelBaseException):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_code = "ROUTING_SERVICE_ERROR"
    default_detail = "Failed to calculate route from the external routing service."


class NoRouteFoundError(RouteFuelBaseException):
    status_code = status.HTTP_404_NOT_FOUND
    default_code = "NO_ROUTE_FOUND"
    default_detail = "No drivable route could be found between the specified locations."


class FuelOptimizationError(RouteFuelBaseException):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_code = "FUEL_OPTIMIZATION_FAILED"
    default_detail = "Unable to optimize fuel stops for the given route."


def custom_exception_handler(exc, context):
    """
    Standardized DRF exception handler ensuring consistent error contract across all endpoints.
    """
    if isinstance(exc, RouteFuelBaseException):
        error_payload = {
            "code": exc.code,
            "message": exc.message,
        }
        if exc.field:
            error_payload["field"] = exc.field
        if exc.suggestions:
            error_payload["suggestions"] = exc.suggestions

        return Response(
            {
                "success": False,
                "error": error_payload,
            },
            status=exc.status_code,
        )

    # Handle standard DRF validation errors
    from rest_framework.views import exception_handler
    response = exception_handler(exc, context)

    if response is not None:
        first_field = None
        first_msg = "Invalid input data."
        if isinstance(response.data, dict):
            for k, v in response.data.items():
                first_field = k
                if isinstance(v, list) and v:
                    first_msg = str(v[0])
                else:
                    first_msg = str(v)
                break
        elif isinstance(response.data, list) and response.data:
            first_msg = str(response.data[0])

        error_payload = {
            "code": "VALIDATION_ERROR",
            "message": first_msg,
        }
        if first_field and first_field != "detail":
            error_payload["field"] = first_field

        return Response(
            {
                "success": False,
                "error": error_payload,
            },
            status=response.status_code,
        )

    # Unhandled 500 exceptions
    logger.exception("Unhandled server exception: %s", exc)
    return Response(
        {
            "success": False,
            "error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected error occurred while processing your request.",
            },
        },
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
