from django.contrib.contenttypes.models import ContentType

from identity.models import (
    AccountType,
    PersonalAccount,
    ProfessionalAccount,
)
from institution.models import InstitutionProfile


class ActivityAccountError(Exception):
    pass


def resolve_active_activity_account(request):
    import json
    from identity.workspace_context import resolve_active_workspace

    workspace, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        try:
            detail = json.loads(workspace_error.content.decode()).get(
                "detail", "The active workspace is unavailable."
            )
        except (ValueError, AttributeError):
            detail = "The active workspace is unavailable."
        raise ActivityAccountError(detail)

    identity = workspace.identity
    account_type = workspace.account_type

    account = None
    legacy_fields = {
        "personal_account": None,
        "institution": None,
    }

    if account_type == AccountType.Type.PERSONAL:
        account = PersonalAccount.objects.filter(
            identity=identity,
            is_active=True,
        ).first()
        legacy_fields["personal_account"] = account

    elif account_type == AccountType.Type.PROFESSIONAL:
        account = ProfessionalAccount.objects.filter(
            identity=identity,
            is_active=True,
        ).first()

    elif account_type == AccountType.Type.INSTITUTION:
        account = InstitutionProfile.objects.filter(
            identity=identity,
            is_active=True,
        ).first()
        legacy_fields["institution"] = account

    elif account_type == AccountType.Type.COMPANY:
        raise ActivityAccountError(
            "Company Activity is unavailable until company membership "
            "verification is implemented."
        )

    if account is None:
        raise ActivityAccountError(
            "The active workspace profile was not found."
        )

    content_type = ContentType.objects.get_for_model(
        account,
        for_concrete_model=False,
    )

    return {
        "account_type": account_type,
        "account": account,
        "content_type": content_type,
        "object_id": str(account.pk),
        "legacy_fields": legacy_fields,
        "identity": identity,
    }


def get_activity_actor_filter(resolved_account):
    return {
        "actor_content_type": resolved_account["content_type"],
        "actor_object_id": resolved_account["object_id"],
    }


def get_activity_publisher_filter(resolved_account):
    return {
        "publisher_content_type": resolved_account["content_type"],
        "publisher_object_id": resolved_account["object_id"],
    }


def get_activity_account_author(account, account_type):
    identity = getattr(account, "identity", None)

    if account_type == "personal":
        return {
            "id": account.id,
            "display_name": account.display_name,
            "username": account.username,
            "profile_photo": (
                account.profile_photo.url
                if account.profile_photo
                else ""
            ),
            "first_name": identity.first_name if identity else "",
            "last_name": identity.last_name if identity else "",
            "account_type": account_type,
        }

    if account_type == "institution":
        return {
            "id": account.id,
            "display_name": account.institution_name,
            "username": identity.username if identity else None,
            "profile_photo": (
                account.logo.url
                if getattr(account, "logo", None)
                else ""
            ),
            "first_name": "",
            "last_name": "",
            "account_type": account_type,
        }

    if account_type == "professional":
        display_name = (
            identity.username
            if identity
            else "Professional Account"
        )
        return {
            "id": account.id,
            "display_name": display_name,
            "username": identity.username if identity else None,
            "profile_photo": "",
            "first_name": identity.first_name if identity else "",
            "last_name": identity.last_name if identity else "",
            "account_type": account_type,
        }

    return {
        "id": account.pk,
        "display_name": str(account),
        "username": None,
        "profile_photo": "",
        "first_name": "",
        "last_name": "",
        "account_type": account_type,
    }


def get_activity_operator(identity):
    if identity is None:
        return None

    return {
        "id": identity.id,
        "username": identity.username,
        "first_name": identity.first_name,
        "last_name": identity.last_name,
    }
