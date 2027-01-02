from uuid import UUID

from django.contrib.contenttypes.models import ContentType
from django.http import JsonResponse

from identity.models import PersonalAccount, UserIdentity
from identity.workspace_context import resolve_active_workspace
from institution.models import InstitutionProfile


def resolve_blog_access(request):
    workspace, error = resolve_active_workspace(request)

    if error:
        return None, error

    identity = workspace.identity
    account_type = workspace.account_type

    if account_type == "personal":
        account = PersonalAccount.objects.filter(
            identity=identity,
        ).first()

        if account is None:
            return None, JsonResponse(
                {"detail": "Personal account not found."},
                status=404,
            )

    elif account_type == "institution":
        account = InstitutionProfile.objects.filter(
            identity=identity,
            is_active=True,
        ).first()

        if account is None:
            return None, JsonResponse(
                {"detail": "Active institution profile not found."},
                status=404,
            )

    else:
        return None, JsonResponse(
            {"detail": "Blog is not available for this workspace."},
            status=403,
        )

    content_type = ContentType.objects.get_for_model(account)

    return {
        "identity": identity,
        "workspace": workspace,
        "account_type": account_type,
        "account": account,
        "content_type": content_type,
        "owner_object_id": account.pk,
        "can_edit": True,
    }, None


def resolve_blog_profile_owner(user_id, account_type):
    if account_type not in ("personal", "institution"):
        return None

    try:
        user_id = UUID(str(user_id))
    except (ValueError, TypeError, AttributeError):
        return None

    identity = UserIdentity.objects.filter(
        user_id=user_id,
        is_active=True,
    ).first()

    if identity is None:
        return None

    if account_type == "personal":
        return PersonalAccount.objects.filter(
            identity=identity,
        ).first()

    if account_type == "institution":
        return InstitutionProfile.objects.filter(
            identity=identity,
            is_active=True,
        ).first()

    return None

def get_blog_owner_filter(access):
    from django.db.models import Q

    return Q(
        owner_content_type=access["content_type"],
        owner_object_id=access["owner_object_id"],
    )

def is_blog_owner(blog, access):
    return (
        blog.owner_content_type_id == access["content_type"].id
        and blog.owner_object_id == access["owner_object_id"]
    )

def get_blog_owner_location(access):
    account = access["account"]

    if access["account_type"] == "personal":
        return account.present_country_id, account.present_location

    if access["account_type"] == "institution":
        return account.country_id, account.administrative_location

    return None, None
