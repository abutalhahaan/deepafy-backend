from django.http import JsonResponse

from .models import AccountType
from .permissions import get_authenticated_identity


WORKSPACE_HEADER = "X-Deepafy-Workspace"


def serialize_workspace(account):
    return {
        "id": account.id,
        "identity_id": account.identity_id,
        "account_type": account.account_type,
        "is_primary": account.is_primary,
        "is_active": account.is_active,
    }


def resolve_active_workspace(request):
    identity = getattr(request, "authenticated_identity", None)

    if identity is None:
        identity = get_authenticated_identity(request)

    if identity is None:
        return None, JsonResponse(
            {"detail": "Authentication credentials were not provided."},
            status=401,
        )

    requested_workspace = (
        request.headers.get(WORKSPACE_HEADER, "").strip().lower()
    )

    accounts = AccountType.objects.filter(
        identity=identity,
        is_active=True,
    )

    if requested_workspace:
        workspace = accounts.filter(
            account_type=requested_workspace
        ).first()

        if workspace is None:
            return None, JsonResponse(
                {"detail": "Selected workspace is not available."},
                status=403,
            )

        return workspace, None

    workspace = accounts.filter(is_primary=True).first()

    if workspace is None:
        return None, JsonResponse(
            {"detail": "No active primary workspace found."},
            status=404,
        )

    return workspace, None
