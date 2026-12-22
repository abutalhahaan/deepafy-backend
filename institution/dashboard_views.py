from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from rest_framework_simplejwt.authentication import JWTAuthentication

from .dashboard_services import get_dashboard_summary


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_dashboard_summary(request):
    period = request.query_params.get("period", "all")
    allowed_periods = {"all", "7d", "30d", "90d", "6m", "1y"}

    if period not in allowed_periods:
        return Response(
            {
                "detail": "Invalid period.",
                "allowed_periods": sorted(allowed_periods),
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        data = get_dashboard_summary(request.user, period=period)
        return Response(data, status=status.HTTP_200_OK)
    except Exception:
        return Response(
            {"detail": "Unable to load institution dashboard summary."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
