from django.test import TestCase
from django.urls import reverse
from django.contrib import admin

from identity.models import UserIdentity
from mail_system.models import (
    SMTPProvider,
    MailCategory,
    MailTemplate,
    MailSystemSetting,
    MailLog,
    MailAdminPermission,
)
from mail_system.services.permissions import grant_mail_admin_permission


class MailAdminAccessTests(TestCase):
    def setUp(self):
        self.superadmin = UserIdentity.objects.create(
            email="superadmin@deepafy.com",
            is_staff=True,
            is_superuser=True,
        )

        self.smtp_admin = UserIdentity.objects.create(
            email="smtpadmin@deepafy.com",
            is_staff=True,
            is_superuser=False,
        )

        self.log_admin = UserIdentity.objects.create(
            email="logadmin@deepafy.com",
            is_staff=True,
            is_superuser=False,
        )

        self.no_permission_admin = UserIdentity.objects.create(
            email="nopermission@deepafy.com",
            is_staff=True,
            is_superuser=False,
        )

        grant_mail_admin_permission(
            self.superadmin,
            self.smtp_admin,
            MailAdminPermission.PermissionCode.SMTP_MANAGE,
        )

        grant_mail_admin_permission(
            self.superadmin,
            self.log_admin,
            MailAdminPermission.PermissionCode.LOG_VIEW,
        )

    def test_superadmin_can_access_all_mail_modules(self):
        models = (
            SMTPProvider,
            MailCategory,
            MailTemplate,
            MailSystemSetting,
            MailLog,
        )

        for model in models:
            model_admin = admin.site._registry[model]
            self.assertTrue(
                model_admin.has_module_permission(
                    type("Request", (), {"user": self.superadmin})()
                )
            )

    def test_smtp_admin_can_only_access_smtp_module(self):
        models = (
            SMTPProvider,
            MailCategory,
            MailTemplate,
            MailSystemSetting,
            MailLog,
        )

        request = type(
            "Request",
            (),
            {"user": self.smtp_admin},
        )()

        for model in models:
            model_admin = admin.site._registry[model]
            expected = model is SMTPProvider
            self.assertEqual(
                model_admin.has_module_permission(request),
                expected,
            )

    def test_log_admin_can_only_view_mail_logs(self):
        request = type(
            "Request",
            (),
            {"user": self.log_admin},
        )()

        for model in (
            SMTPProvider,
            MailCategory,
            MailTemplate,
            MailSystemSetting,
        ):
            self.assertFalse(
                admin.site._registry[model].has_module_permission(request)
            )

        log_model_admin = admin.site._registry[MailLog]

        self.assertTrue(log_model_admin.has_module_permission(request))
        self.assertTrue(log_model_admin.has_view_permission(request))
        self.assertFalse(log_model_admin.has_add_permission(request))
        self.assertFalse(log_model_admin.has_change_permission(request))
        self.assertFalse(log_model_admin.has_delete_permission(request))

    def test_admin_without_permission_cannot_access_mail_modules(self):
        request = type(
            "Request",
            (),
            {"user": self.no_permission_admin},
        )()

        for model in (
            SMTPProvider,
            MailCategory,
            MailTemplate,
            MailSystemSetting,
            MailLog,
        ):
            self.assertFalse(
                admin.site._registry[model].has_module_permission(request)
            )

    def test_direct_smtp_url_denied_without_permission(self):
        self.client.force_login(self.no_permission_admin)

        response = self.client.get(
            reverse("admin:mail_system_smtpprovider_changelist")
        )

        self.assertEqual(response.status_code, 403)

    def test_direct_smtp_url_allowed_with_permission(self):
        self.client.force_login(self.smtp_admin)

        response = self.client.get(
            reverse("admin:mail_system_smtpprovider_changelist")
        )

        self.assertEqual(response.status_code, 200)

    def test_direct_mail_log_url_allowed_for_log_viewer(self):
        self.client.force_login(self.log_admin)

        response = self.client.get(
            reverse("admin:mail_system_maillog_changelist")
        )

        self.assertEqual(response.status_code, 200)


class MailPermissionManagementAdminTests(TestCase):
    def setUp(self):
        from mail_system.models import MailAdminPermissionAudit

        self.Audit = MailAdminPermissionAudit

        self.superadmin = UserIdentity.objects.create(
            email="permission-superadmin@deepafy.com",
            is_staff=True,
            is_superuser=True,
        )
        self.target_admin = UserIdentity.objects.create(
            email="target-admin@deepafy.com",
            is_staff=True,
            is_superuser=False,
        )
        self.ordinary_admin = UserIdentity.objects.create(
            email="ordinary-admin@deepafy.com",
            is_staff=True,
            is_superuser=False,
        )

        self.permission_url = reverse(
            "admin:mail_system_mailadminpermission_changelist"
        )
        self.permission_add_url = reverse(
            "admin:mail_system_mailadminpermission_add"
        )
        self.audit_url = reverse(
            "admin:mail_system_mailadminpermissionaudit_changelist"
        )

    def test_superadmin_can_access_permission_and_audit_modules(self):
        self.client.force_login(self.superadmin)

        self.assertEqual(self.client.get(self.permission_url).status_code, 200)
        self.assertEqual(self.client.get(self.audit_url).status_code, 200)
        self.assertEqual(
            self.client.get(self.permission_add_url).status_code, 200
        )

    def test_ordinary_admin_cannot_access_permission_management(self):
        self.client.force_login(self.ordinary_admin)

        self.assertEqual(self.client.get(self.permission_url).status_code, 403)
        self.assertEqual(
            self.client.get(self.permission_add_url).status_code, 403
        )
        self.assertEqual(self.client.get(self.audit_url).status_code, 403)

    def test_superadmin_can_grant_permission_and_create_audit(self):
        self.client.force_login(self.superadmin)

        response = self.client.post(
            self.permission_add_url,
            {
                "user": self.target_admin.pk,
                "permission": MailAdminPermission.PermissionCode.SMTP_MANAGE,
                "note": "SMTP access required",
            },
        )

        self.assertEqual(response.status_code, 302)

        permission = MailAdminPermission.objects.get(
            user=self.target_admin,
            permission=MailAdminPermission.PermissionCode.SMTP_MANAGE,
        )
        self.assertTrue(permission.is_active)

        audit = self.Audit.objects.get(
            target_user=self.target_admin,
            permission=MailAdminPermission.PermissionCode.SMTP_MANAGE,
        )
        self.assertEqual(audit.action, self.Audit.Action.GRANTED)
        self.assertEqual(audit.actor, self.superadmin)
        self.assertEqual(audit.note, "SMTP access required")

    def test_duplicate_grant_does_not_create_duplicate_audit(self):
        self.client.force_login(self.superadmin)

        payload = {
            "user": self.target_admin.pk,
            "permission": MailAdminPermission.PermissionCode.LOG_VIEW,
            "note": "Log access",
        }

        first_response = self.client.post(self.permission_add_url, payload)
        second_response = self.client.post(self.permission_add_url, payload)

        self.assertEqual(first_response.status_code, 302)
        self.assertEqual(second_response.status_code, 302)
        self.assertEqual(
            MailAdminPermission.objects.filter(
                user=self.target_admin,
                permission=MailAdminPermission.PermissionCode.LOG_VIEW,
            ).count(),
            1,
        )
        self.assertEqual(
            self.Audit.objects.filter(
                target_user=self.target_admin,
                permission=MailAdminPermission.PermissionCode.LOG_VIEW,
                action=self.Audit.Action.GRANTED,
            ).count(),
            1,
        )

    def test_superadmin_can_revoke_permission_and_create_audit(self):
        permission = grant_mail_admin_permission(
            self.superadmin,
            self.target_admin,
            MailAdminPermission.PermissionCode.CATEGORY_MANAGE,
        )

        self.client.force_login(self.superadmin)

        response = self.client.post(
            self.permission_url,
            {
                "action": "revoke_selected_permissions",
                "_selected_action": [str(permission.pk)],
                "index": "0",
                "select_across": "0",
            },
        )

        self.assertEqual(response.status_code, 302)

        permission.refresh_from_db()
        self.assertFalse(permission.is_active)

        self.assertTrue(
            self.Audit.objects.filter(
                target_user=self.target_admin,
                permission=MailAdminPermission.PermissionCode.CATEGORY_MANAGE,
                action=self.Audit.Action.REVOKED,
                actor=self.superadmin,
            ).exists()
        )

    def test_permission_and_audit_records_cannot_be_deleted(self):
        from mail_system.models import MailAdminPermissionAudit

        permission_admin = admin.site._registry[MailAdminPermission]
        audit_admin = admin.site._registry[MailAdminPermissionAudit]

        request = type(
            "Request",
            (),
            {"user": self.superadmin},
        )()

        self.assertFalse(permission_admin.has_delete_permission(request))
        self.assertFalse(audit_admin.has_add_permission(request))
        self.assertFalse(audit_admin.has_change_permission(request))
        self.assertFalse(audit_admin.has_delete_permission(request))
