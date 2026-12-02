from django.test import TestCase

from identity.models import UserIdentity
from mail_system.models import (
    MailAdminPermission,
    MailAdminPermissionAudit,
)
from mail_system.services.permissions import (
    grant_mail_admin_permission,
    revoke_mail_admin_permission,
    has_mail_admin_permission,
)


class MailAdminPermissionServiceTests(TestCase):
    def setUp(self):
        self.superadmin = UserIdentity.objects.create(
            email="superadmin@deepafy.com",
            is_staff=True,
            is_superuser=True,
        )

        self.admin = UserIdentity.objects.create(
            email="admin@deepafy.com",
            is_staff=True,
            is_superuser=False,
        )

        self.normal_user = UserIdentity.objects.create(
            email="user@deepafy.com",
            is_staff=False,
        )

        self.permission = MailAdminPermission.PermissionCode.SMTP_MANAGE

    def test_superadmin_can_grant_permission(self):
        result = grant_mail_admin_permission(
            self.superadmin,
            self.admin,
            self.permission,
        )

        self.assertTrue(result.is_active)
        self.assertTrue(
            has_mail_admin_permission(self.admin, self.permission)
        )
        self.assertEqual(MailAdminPermissionAudit.objects.count(), 1)

    def test_duplicate_grant_does_not_create_duplicate_audit(self):
        grant_mail_admin_permission(
            self.superadmin, self.admin, self.permission
        )
        grant_mail_admin_permission(
            self.superadmin, self.admin, self.permission
        )

        self.assertEqual(MailAdminPermission.objects.count(), 1)
        self.assertEqual(MailAdminPermissionAudit.objects.count(), 1)

    def test_superadmin_can_revoke_permission(self):
        grant_mail_admin_permission(
            self.superadmin, self.admin, self.permission
        )

        result = revoke_mail_admin_permission(
            self.superadmin, self.admin, self.permission
        )

        self.assertTrue(result)
        self.assertFalse(
            has_mail_admin_permission(self.admin, self.permission)
        )
        self.assertEqual(MailAdminPermissionAudit.objects.count(), 2)

    def test_revoked_permission_can_be_granted_again(self):
        grant_mail_admin_permission(
            self.superadmin, self.admin, self.permission
        )
        revoke_mail_admin_permission(
            self.superadmin, self.admin, self.permission
        )
        grant_mail_admin_permission(
            self.superadmin, self.admin, self.permission
        )

        self.assertTrue(
            has_mail_admin_permission(self.admin, self.permission)
        )
        self.assertEqual(MailAdminPermission.objects.count(), 1)
        self.assertEqual(MailAdminPermissionAudit.objects.count(), 3)

    def test_non_superadmin_cannot_grant_permission(self):
        with self.assertRaises(PermissionError):
            grant_mail_admin_permission(
                self.admin, self.normal_user, self.permission
            )

        self.assertEqual(MailAdminPermission.objects.count(), 0)
        self.assertEqual(MailAdminPermissionAudit.objects.count(), 0)

    def test_non_superadmin_cannot_revoke_permission(self):
        grant_mail_admin_permission(
            self.superadmin, self.admin, self.permission
        )

        with self.assertRaises(PermissionError):
            revoke_mail_admin_permission(
                self.admin, self.admin, self.permission
            )

        self.assertTrue(
            has_mail_admin_permission(self.admin, self.permission)
        )

    def test_non_staff_user_cannot_receive_permission(self):
        with self.assertRaises(ValueError):
            grant_mail_admin_permission(
                self.superadmin, self.normal_user, self.permission
            )

    def test_superuser_always_has_mail_permission(self):
        self.assertTrue(
            has_mail_admin_permission(self.superadmin, self.permission)
        )

    def test_unknown_permission_is_rejected(self):
        with self.assertRaises(ValueError):
            grant_mail_admin_permission(
                self.superadmin, self.admin, "unknown_permission"
            )

    def test_revoking_missing_permission_returns_false(self):
        result = revoke_mail_admin_permission(
            self.superadmin, self.admin, self.permission
        )

        self.assertFalse(result)
        self.assertEqual(MailAdminPermissionAudit.objects.count(), 0)
