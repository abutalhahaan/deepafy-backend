import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .models import AccountType
from .permissions import require_authentication
from .workspace_context import (
    resolve_active_workspace,
    serialize_workspace,
)


@require_http_methods(["GET"])
@require_authentication
def workspace_context(request):
    active_workspace, error = resolve_active_workspace(request)

    if error:
        return error

    workspaces = AccountType.objects.filter(
        identity=request.authenticated_identity,
        is_active=True,
    )

    return JsonResponse({
        "identity_id": request.authenticated_identity.id,
        "active_workspace": serialize_workspace(active_workspace),
        "workspaces": [
            serialize_workspace(workspace)
            for workspace in workspaces
        ],
    })


@csrf_exempt
@require_http_methods(["POST"])
@require_authentication
def workspace_switch(request):
    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"detail": "Invalid JSON."}, status=400)

    account_type = str(data.get("account_type", "")).strip().lower()

    valid_types = {
        value for value, _label in AccountType.Type.choices
    }

    if not account_type:
        return JsonResponse(
            {"detail": "account_type is required."},
            status=400,
        )

    if account_type not in valid_types:
        return JsonResponse(
            {"detail": "Invalid account_type."},
            status=400,
        )

    workspace = AccountType.objects.filter(
        identity=request.authenticated_identity,
        account_type=account_type,
        is_active=True,
    ).first()

    if workspace is None:
        return JsonResponse(
            {"detail": "Selected workspace is not available."},
            status=403,
        )

    return JsonResponse({
        "success": True,
        "active_workspace": serialize_workspace(workspace),
        "message": "Workspace validated. Use X-Deepafy-Workspace on subsequent API requests.",
    })
