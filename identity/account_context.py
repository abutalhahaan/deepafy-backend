import json

from django.contrib.contenttypes.models import ContentType

from .models import AccountType, PersonalAccount
from .workspace_context import resolve_active_workspace
from institution.models import InstitutionProfile


class AccountContextError(Exception):
    """Raised when an active account cannot be resolved."""


def resolve_account_for_identity(identity, account_type):
    """
    Resolve an identity and account type to its actual active account.

    Professional is retained as a legacy workspace alias for PersonalAccount.
    Company remains unavailable until its account model and membership
    resolution are implemented.
    """
    if identity is None:
        raise AccountContextError("Identity is required.")

    requested_type = str(account_type or "").strip().lower()

    if requested_type == AccountType.Type.PERSONAL:
        canonical_type = AccountType.Type.PERSONAL
        account_model = PersonalAccount

    elif requested_type == AccountType.Type.PROFESSIONAL:
        canonical_type = AccountType.Type.PERSONAL
        account_model = PersonalAccount

    elif requested_type == AccountType.Type.INSTITUTION:
        canonical_type = AccountType.Type.INSTITUTION
        account_model = InstitutionProfile

    elif requested_type == AccountType.Type.COMPANY:
        raise AccountContextError(
            "Company Account is unavailable until company membership "
            "verification is implemented."
        )

    else:
        raise AccountContextError("Unsupported account type.")

    account = account_model.objects.filter(
        identity=identity,
        is_active=True,
    ).first()

    if account is None:
        raise AccountContextError(
            "The active account profile was not found."
        )

    legacy_fields = {
        "personal_account": None,
        "institution": None,
    }

    if canonical_type == AccountType.Type.PERSONAL:
        legacy_fields["personal_account"] = account

    elif canonical_type == AccountType.Type.INSTITUTION:
        legacy_fields["institution"] = account

    content_type = ContentType.objects.get_for_model(
        account,
        for_concrete_model=False,
    )

    return {
        "identity": identity,
        "account_type": canonical_type,
        "requested_account_type": requested_type,
        "account": account,
        "content_type": content_type,
        "object_id": str(account.pk),
        "legacy_fields": legacy_fields,
    }


def resolve_active_account(request):
    """
    Resolve the authenticated identity's selected active workspace
    into its actual active account object.
    """
    workspace, workspace_error = resolve_active_workspace(request)

    if workspace_error is not None:
        try:
            detail = json.loads(
                workspace_error.content.decode()
            ).get(
                "detail",
                "The active workspace is unavailable.",
            )
        except (ValueError, AttributeError, TypeError):
            detail = "The active workspace is unavailable."

        raise AccountContextError(detail)

    resolved = resolve_account_for_identity(
        workspace.identity,
        workspace.account_type,
    )

    resolved["workspace"] = workspace
    resolved["workspace_type"] = workspace.account_type

    return resolved
