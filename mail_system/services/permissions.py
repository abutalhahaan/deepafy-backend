from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from mail_system.models import (
    MailAdminPermission,
    MailAdminPermissionAudit,
)


User = get_user_model()


def _validate_permission_actor(actor):
    if (
        not actor
        or not actor.is_authenticated
        or not actor.is_active
        or not actor.is_superuser
    ):
        raise PermissionError(
            "Only an active Superuser can manage mail permissions."
        )


def _validate_target_admin(target_user):
    if (
        not target_user
        or not target_user.is_active
        or not target_user.is_staff
        or target_user.is_superuser
    ):
        raise ValueError(
            "Permission can only be assigned to an active staff admin."
        )


def _validate_permission_code(permission):
    valid_codes = MailAdminPermission.PermissionCode.values

    if permission not in valid_codes:
        raise ValueError("Invalid mail permission code.")


@transaction.atomic
def grant_mail_admin_permission(
    actor,
    target_user,
    permission,
    note="",
):
    _validate_permission_actor(actor)
    _validate_target_admin(target_user)
    _validate_permission_code(permission)

    permission_obj, created = MailAdminPermission.objects.get_or_create(
        user=target_user,
        permission=permission,
        defaults={
            "is_active": True,
            "granted_by": actor,
            "granted_at": timezone.now(),
        },
    )

    changed = created

    if not created and not permission_obj.is_active:
        permission_obj.is_active = True
        permission_obj.granted_by = actor
        permission_obj.granted_at = timezone.now()
        permission_obj.save(
            update_fields=[
                "is_active",
                "granted_by",
                "granted_at",
                "updated_at",
            ]
        )
        changed = True

    if changed:
        MailAdminPermissionAudit.objects.create(
            actor=actor,
            target_user=target_user,
            target_email=target_user.email,
            permission=permission,
            action=MailAdminPermissionAudit.Action.GRANTED,
            note=note,
        )

    return permission_obj


@transaction.atomic
def revoke_mail_admin_permission(
    actor,
    target_user,
    permission,
    note="",
):
    _validate_permission_actor(actor)
    _validate_target_admin(target_user)
    _validate_permission_code(permission)

    permission_obj = MailAdminPermission.objects.select_for_update().filter(
        user=target_user,
        permission=permission,
        is_active=True,
    ).first()

    if permission_obj is None:
        return False

    permission_obj.is_active = False
    permission_obj.save(
        update_fields=["is_active", "updated_at"]
    )

    MailAdminPermissionAudit.objects.create(
        actor=actor,
        target_user=target_user,
        target_email=target_user.email,
        permission=permission,
        action=MailAdminPermissionAudit.Action.REVOKED,
        note=note,
    )

    return True


def has_mail_admin_permission(user, permission):
    if not user or not user.is_authenticated or not user.is_active:
        return False

    if user.is_superuser:
        return True

    if permission not in MailAdminPermission.PermissionCode.values:
        return False

    return MailAdminPermission.objects.filter(
        user=user,
        permission=permission,
        is_active=True,
    ).exists()
