import logging

from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from rest_framework_simplejwt.authentication import JWTAuthentication

from identity.models import AccountType
from activity.services import (
    ActivityAccountError,
    resolve_active_activity_account,
)
from activity.dashboard_services import (
    ALLOWED_PERIODS,
    get_account_engagement_summary,
)


logger = logging.getLogger(__name__)


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def central_dashboard_engagement(request):
    period = request.query_params.get("period", "all")

    if period not in ALLOWED_PERIODS:
        return Response(
            {
                "detail": "Invalid period.",
                "allowed_periods": sorted(ALLOWED_PERIODS),
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return Response(
            {"detail": str(exc)},
            status=status.HTTP_400_BAD_REQUEST,
        )

    account_type = resolved["account_type"]

    if account_type not in {
        AccountType.Type.PERSONAL,
        AccountType.Type.INSTITUTION,
    }:
        return Response(
            {
                "detail": (
                    "Central Dashboard is currently available for "
                    "Personal and Institution accounts."
                )
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    try:
        summary = get_account_engagement_summary(
            resolved["account"],
            period=period,
        )
    except Exception:
        logger.exception("Unable to load central dashboard engagement.")
        return Response(
            {"detail": "Unable to load dashboard engagement."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    return Response(
        {
            "account": {
                "id": resolved["account"].pk,
                "type": account_type,
            },
            "engagement": summary,
        },
        status=status.HTTP_200_OK,
    )
