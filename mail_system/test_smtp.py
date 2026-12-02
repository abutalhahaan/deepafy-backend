from django.contrib import admin
from unittest.mock import patch

from django.test import TestCase

from mail_system.forms import SMTPProviderAdminForm
from mail_system.models import SMTPProvider, MailLog, MailCategory, MailTemplate
from mail_system.services.encryption import (
    encrypt_smtp_password,
    decrypt_smtp_password,
)
from mail_system.services.smtp import test_smtp_connection


class SMTPProviderFormTests(TestCase):
    def setUp(self):
        self.provider = SMTPProvider.objects.create(
            name="Test SMTP",
            host="smtp.example.com",
            port=587,
            username="test@example.com",
            encrypted_password=encrypt_smtp_password("old-secret"),
            use_tls=True,
            use_ssl=False,
            timeout_seconds=20,
            is_active=True,
        )

    def get_form_data(self, **overrides):
        data = {
            "name": self.provider.name,
            "host": self.provider.host,
            "port": self.provider.port,
            "username": self.provider.username,
            "password": "",
            "use_tls": True,
            "use_ssl": False,
            "timeout_seconds": 20,
            "is_active": True,
        }
        data.update(overrides)
        return data

    def test_tls_and_ssl_cannot_both_be_enabled(self):
        form = SMTPProviderAdminForm(
            data=self.get_form_data(use_tls=True, use_ssl=True),
            instance=self.provider,
        )
        self.assertFalse(form.is_valid())

    def test_blank_password_preserves_existing_password(self):
        form = SMTPProviderAdminForm(
            data=self.get_form_data(password=""),
            instance=self.provider,
        )
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(
            decrypt_smtp_password(saved.encrypted_password),
            "old-secret",
        )

    def test_new_password_is_encrypted(self):
        form = SMTPProviderAdminForm(
            data=self.get_form_data(password="new-secret"),
            instance=self.provider,
        )
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertNotEqual(saved.encrypted_password, "new-secret")
        self.assertEqual(
            decrypt_smtp_password(saved.encrypted_password),
            "new-secret",
        )


class SMTPConnectionTests(TestCase):
    def setUp(self):
        self.provider = SMTPProvider.objects.create(
            name="Connection Test",
            host="smtp.example.com",
            port=587,
            username="",
            encrypted_password="",
            use_tls=True,
            use_ssl=False,
            timeout_seconds=20,
            is_active=True,
        )

    @patch("mail_system.services.smtp.EmailBackend")
    def test_successful_connection(self, mock_backend):
        success, detail = test_smtp_connection(self.provider)
        self.assertTrue(success)
        self.assertIn("successful", detail)
        mock_backend.return_value.open.assert_called_once()
        mock_backend.return_value.close.assert_called_once()

    @patch("mail_system.services.smtp.EmailBackend")
    def test_connection_failure_returns_safe_message(self, mock_backend):
        mock_backend.return_value.open.side_effect = Exception("SMTP secret")
        success, detail = test_smtp_connection(self.provider)
        self.assertFalse(success)
        self.assertEqual(
            detail,
            "SMTP connection failed. Check server settings and credentials.",
        )
        self.assertNotIn("SMTP secret", detail)

    @patch("mail_system.services.smtp.EmailBackend")
    def test_inactive_provider_blocks_connection(self, mock_backend):
        self.provider.is_active = False
        self.provider.save()
        success, detail = test_smtp_connection(self.provider)
        self.assertFalse(success)
        self.assertEqual(detail, "SMTP Provider is inactive.")
        mock_backend.assert_not_called()

    @patch("mail_system.services.smtp.EmailBackend")
    def test_missing_password_blocks_authenticated_provider(self, mock_backend):
        self.provider.username = "test@example.com"
        self.provider.save()
        success, detail = test_smtp_connection(self.provider)
        self.assertFalse(success)
        self.assertEqual(detail, "SMTP password is not configured.")
        mock_backend.assert_not_called()


class MultipleRecipientTests(TestCase):
    def setUp(self):
        self.provider = SMTPProvider.objects.create(
            name="Recipient Test SMTP",
            host="smtp.example.com",
            port=587,
            is_active=True,
        )

        from mail_system.models import MailCategory, MailSystemSetting

        MailSystemSetting.objects.create(
            is_enabled=True,
            default_provider=self.provider,
            default_sender_name="Deepafy",
            default_no_reply_email="no-reply@deepafy.com",
        )

        MailCategory.objects.create(
            code="recipient-test",
            name="Recipient Test",
            sender_name="Deepafy",
            sender_email="mail@deepafy.com",
            allow_replies=False,
            is_active=True,
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives.send")
    def test_duplicate_recipients_receive_one_email(self, mock_send):
        mock_send.return_value = 1

        from mail_system.services.sender import send_category_email

        result = send_category_email(
            category_code="recipient-test",
            recipient_list=[
                "user@example.com",
                "USER@example.com",
                " user@example.com ",
            ],
            subject="Test",
            message="Test message",
        )

        self.assertEqual(result, {"sent": 1, "failed": 0})
        self.assertEqual(MailLog.objects.count(), 1)
        mock_send.assert_called_once()

    @patch("mail_system.services.sender.EmailMultiAlternatives.send")
    def test_multiple_recipients_create_separate_logs(self, mock_send):
        mock_send.return_value = 1

        from mail_system.services.sender import send_category_email

        result = send_category_email(
            category_code="recipient-test",
            recipient_list=[
                "one@example.com",
                "two@example.com",
                "three@example.com",
            ],
            subject="Test",
            message="Test message",
        )

        self.assertEqual(result, {"sent": 3, "failed": 0})
        self.assertEqual(MailLog.objects.count(), 3)
        self.assertEqual(mock_send.call_count, 3)
        self.assertEqual(
            set(MailLog.objects.values_list("recipient", flat=True)),
            {"one@example.com", "two@example.com", "three@example.com"},
        )


class SMTPEncryptionSecurityTests(TestCase):
    def test_password_encryption_round_trip(self):
        from cryptography.fernet import Fernet
        from django.test import override_settings

        key = Fernet.generate_key().decode()

        with override_settings(MAIL_ENCRYPTION_KEY=key):
            encrypted = encrypt_smtp_password("smtp-secret")
            self.assertNotEqual(encrypted, "smtp-secret")
            self.assertEqual(
                decrypt_smtp_password(encrypted),
                "smtp-secret",
            )

    def test_wrong_key_rejects_decryption(self):
        from cryptography.fernet import Fernet
        from django.test import override_settings

        original_key = Fernet.generate_key().decode()
        wrong_key = Fernet.generate_key().decode()

        with override_settings(MAIL_ENCRYPTION_KEY=original_key):
            encrypted = encrypt_smtp_password("smtp-secret")

        with override_settings(MAIL_ENCRYPTION_KEY=wrong_key):
            with self.assertRaisesMessage(
                ValueError,
                "Unable to decrypt SMTP password.",
            ):
                decrypt_smtp_password(encrypted)

    def test_missing_encryption_key_blocks_encryption(self):
        from django.test import override_settings

        with override_settings(MAIL_ENCRYPTION_KEY=None):
            with self.assertRaisesMessage(
                RuntimeError,
                "MAIL_ENCRYPTION_KEY is not configured.",
            ):
                encrypt_smtp_password("smtp-secret")

    def test_empty_password_returns_empty_string(self):
        self.assertEqual(encrypt_smtp_password(""), "")
        self.assertEqual(decrypt_smtp_password(""), "")


class GlobalMailSettingsSingletonTests(TestCase):
    def test_global_settings_uses_fixed_primary_key(self):
        from mail_system.models import MailSystemSetting

        setting = MailSystemSetting.objects.create(is_enabled=True)
        self.assertEqual(setting.pk, 1)

    def test_duplicate_global_settings_creation_is_blocked(self):
        from django.db import IntegrityError, transaction
        from mail_system.models import MailSystemSetting

        MailSystemSetting.objects.create(is_enabled=True)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MailSystemSetting.objects.create(is_enabled=False)

        self.assertEqual(MailSystemSetting.objects.count(), 1)

    def test_global_settings_cannot_be_deleted(self):
        from mail_system.models import MailSystemSetting

        setting = MailSystemSetting.objects.create(is_enabled=True)

        with self.assertRaisesMessage(
            TypeError,
            "Mail System Settings cannot be deleted.",
        ):
            setting.delete()

        self.assertTrue(MailSystemSetting.objects.filter(pk=1).exists())

    def test_admin_blocks_add_and_delete_permissions(self):
        from django.contrib import admin
        from django.test import RequestFactory
        from mail_system.admin import MailSystemSettingAdmin
        from mail_system.models import MailSystemSetting

        model_admin = MailSystemSettingAdmin(
            MailSystemSetting,
            admin.site,
        )
        request = RequestFactory().get("/admin/")
        from identity.models import UserIdentity
        request.user = UserIdentity.objects.create(
            email="settings-superadmin@deepafy.com",
            is_staff=True,
            is_superuser=True,
        )

        MailSystemSetting.objects.create(is_enabled=True)

        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))


class MailLogSensitiveDataTests(TestCase):
    def setUp(self):
        from mail_system.models import MailCategory, MailSystemSetting

        provider = SMTPProvider.objects.create(
            name="Privacy Test SMTP",
            host="smtp.example.com",
            port=587,
            is_active=True,
        )

        MailSystemSetting.objects.create(
            is_enabled=True,
            default_provider=provider,
            default_no_reply_email="no-reply@deepafy.com",
        )

        MailCategory.objects.create(
            code="privacy-test",
            name="Privacy Test",
            sender_name="Deepafy",
            sender_email="mail@deepafy.com",
            allow_replies=False,
            is_active=True,
        )

    def test_mail_log_has_no_sensitive_content_fields(self):
        sensitive_fields = {
            "body",
            "text_body",
            "html_body",
            "otp",
            "password",
            "smtp_password",
        }

        actual_fields = {
            field.name.lower()
            for field in MailLog._meta.get_fields()
        }

        self.assertTrue(sensitive_fields.isdisjoint(actual_fields))

    @patch("mail_system.services.sender.EmailMultiAlternatives.send")
    def test_email_body_secrets_are_not_stored_in_mail_log(self, mock_send):
        mock_send.return_value = 1

        from mail_system.services.sender import send_category_email

        secret_content = "OTP-839271 PASSWORD-super-secret"

        result = send_category_email(
            category_code="privacy-test",
            recipient_list=["user@example.com"],
            subject="Security Notification",
            message=secret_content,
        )

        self.assertEqual(result, {"sent": 1, "failed": 0})

        log = MailLog.objects.get()
        stored_values = " ".join(
            str(getattr(log, field.name, "") or "")
            for field in MailLog._meta.concrete_fields
        )

        self.assertNotIn("839271", stored_values)
        self.assertNotIn("super-secret", stored_values)

    @patch(
        "mail_system.services.sender.EmailMultiAlternatives.send",
        side_effect=Exception("OTP-839271 PASSWORD-super-secret"),
    )
    def test_smtp_failure_does_not_store_sensitive_exception(self, mock_send):
        from mail_system.services.sender import send_category_email

        result = send_category_email(
            category_code="privacy-test",
            recipient_list=["user@example.com"],
            subject="Security Notification",
            message="OTP-839271 PASSWORD-super-secret",
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})

        log = MailLog.objects.get()
        self.assertNotIn("839271", log.error_message)
        self.assertNotIn("super-secret", log.error_message)
        self.assertEqual(
            log.error_message,
            "Email delivery failed. Check server logs.",
        )


class MailSystemAdminAuditTests(TestCase):
    def test_mail_log_admin_is_read_only(self):
        from mail_system.admin import MailLogAdmin
        from mail_system.models import MailLog

        model_admin = MailLogAdmin(MailLog, admin.site)

        self.assertFalse(model_admin.has_add_permission(None))
        self.assertFalse(model_admin.has_change_permission(None))
        self.assertFalse(model_admin.has_delete_permission(None))

    def test_mail_log_admin_search_fields(self):
        from mail_system.admin import MailLogAdmin
        from mail_system.models import MailLog

        model_admin = MailLogAdmin(MailLog, admin.site)

        self.assertIn("recipient", model_admin.search_fields)
        self.assertIn("subject", model_admin.search_fields)

    def test_mail_log_admin_filters(self):
        from mail_system.admin import MailLogAdmin
        from mail_system.models import MailLog

        model_admin = MailLogAdmin(MailLog, admin.site)

        self.assertIn("status", model_admin.list_filter)
        self.assertIn("category", model_admin.list_filter)
        self.assertIn("created_at", model_admin.list_filter)

    def test_smtp_admin_does_not_expose_encrypted_password(self):
        from mail_system.admin import SMTPProviderAdmin
        from mail_system.models import SMTPProvider

        model_admin = SMTPProviderAdmin(SMTPProvider, admin.site)

        self.assertIn("encrypted_password", model_admin.exclude)

    def test_smtp_admin_uses_secure_password_form(self):
        from mail_system.admin import SMTPProviderAdmin
        from mail_system.forms import SMTPProviderAdminForm
        from mail_system.models import SMTPProvider

        model_admin = SMTPProviderAdmin(SMTPProvider, admin.site)

        self.assertIs(model_admin.form, SMTPProviderAdminForm)
        self.assertIn("password", model_admin.form.base_fields)

    def test_smtp_admin_has_test_connection_action(self):
        from mail_system.admin import SMTPProviderAdmin
        from mail_system.models import SMTPProvider

        model_admin = SMTPProviderAdmin(SMTPProvider, admin.site)

        self.assertIn("test_connection", model_admin.actions)


class SMTPProviderAdminActionTests(TestCase):
    def setUp(self):
        from mail_system.admin import SMTPProviderAdmin

        self.provider = SMTPProvider.objects.create(
            name="Admin Action SMTP",
            host="smtp.example.com",
            port=587,
            is_active=True,
        )

        self.model_admin = SMTPProviderAdmin(SMTPProvider, admin.site)

    @patch("mail_system.admin.test_smtp_connection")
    def test_admin_action_reports_success(self, mock_test):
        from django.contrib import messages
        from django.test import RequestFactory
        from unittest.mock import patch as mock_patch

        mock_test.return_value = (True, "SMTP connection successful.")
        request = RequestFactory().post("/admin/")

        with mock_patch.object(self.model_admin, "message_user") as mock_message:
            self.model_admin.test_connection(
                request,
                SMTPProvider.objects.filter(pk=self.provider.pk),
            )

        mock_test.assert_called_once_with(self.provider)
        mock_message.assert_called_once()
        self.assertEqual(mock_message.call_args.kwargs["level"], messages.SUCCESS)

    @patch("mail_system.admin.test_smtp_connection")
    def test_admin_action_reports_failure(self, mock_test):
        from django.contrib import messages
        from django.test import RequestFactory
        from unittest.mock import patch as mock_patch

        mock_test.return_value = (
            False,
            "SMTP connection failed. Check server settings and credentials.",
        )
        request = RequestFactory().post("/admin/")

        with mock_patch.object(self.model_admin, "message_user") as mock_message:
            self.model_admin.test_connection(
                request,
                SMTPProvider.objects.filter(pk=self.provider.pk),
            )

        mock_test.assert_called_once_with(self.provider)
        mock_message.assert_called_once()
        self.assertEqual(mock_message.call_args.kwargs["level"], messages.ERROR)


class MailCategoryAdminAuditTests(TestCase):
    def setUp(self):
        from mail_system.admin import MailCategoryAdmin

        self.category = MailCategory.objects.create(
            code="admin-category-test",
            name="Admin Category Test",
            sender_name="Deepafy",
            sender_email="mail@deepafy.com",
            allow_replies=False,
            is_active=True,
        )
        self.model_admin = MailCategoryAdmin(MailCategory, admin.site)

    def test_category_reply_setting_can_be_saved(self):
        self.category.allow_replies = True
        self.category.reply_to_email = "help@deepafy.com"
        self.category.save()

        self.category.refresh_from_db()
        self.assertTrue(self.category.allow_replies)
        self.assertEqual(
            self.category.reply_to_email,
            "help@deepafy.com",
        )

    def test_category_no_reply_setting_can_be_saved(self):
        self.category.allow_replies = False
        self.category.reply_to_email = ""
        self.category.save()

        self.category.refresh_from_db()
        self.assertFalse(self.category.allow_replies)
        self.assertEqual(self.category.reply_to_email, "")

    def test_category_active_status_can_be_changed(self):
        self.category.is_active = False
        self.category.save()

        self.category.refresh_from_db()
        self.assertFalse(self.category.is_active)

    def test_category_admin_search_and_filters(self):
        self.assertIn("name", self.model_admin.search_fields)
        self.assertIn("code", self.model_admin.search_fields)
        self.assertIn("sender_email", self.model_admin.search_fields)
        self.assertIn("allow_replies", self.model_admin.list_filter)
        self.assertIn("is_active", self.model_admin.list_filter)


class MailTemplateAdminAuditTests(TestCase):
    def setUp(self):
        from mail_system.admin import MailTemplateAdmin

        self.category = MailCategory.objects.create(
            code="template-admin-test",
            name="Template Admin Test",
        )
        self.template = MailTemplate.objects.create(
            category=self.category,
            template_key="template-admin-audit",
            name="Template Admin Audit",
            subject="Original Subject",
            text_body="Original body",
            is_active=True,
        )
        self.model_admin = MailTemplateAdmin(MailTemplate, admin.site)

    def test_template_can_be_created(self):
        template = MailTemplate.objects.create(
            category=self.category,
            template_key="template-create-audit",
            name="Created Template",
            subject="Created Subject",
            text_body="Created body",
        )

        self.assertTrue(
            MailTemplate.objects.filter(pk=template.pk).exists()
        )

    def test_template_content_can_be_updated(self):
        self.template.subject = "Updated Subject"
        self.template.text_body = "Updated body"
        self.template.save()

        self.template.refresh_from_db()
        self.assertEqual(self.template.subject, "Updated Subject")
        self.assertEqual(self.template.text_body, "Updated body")

    def test_template_active_status_can_be_changed(self):
        self.template.is_active = False
        self.template.save()

        self.template.refresh_from_db()
        self.assertFalse(self.template.is_active)

    def test_template_admin_search_and_filters(self):
        self.assertIn("name", self.model_admin.search_fields)
        self.assertIn("template_key", self.model_admin.search_fields)
        self.assertIn("subject", self.model_admin.search_fields)
        self.assertIn("category", self.model_admin.list_filter)
        self.assertIn("is_active", self.model_admin.list_filter)


class GlobalMailSettingsAdminAuditTests(TestCase):
    def setUp(self):
        from mail_system.models import MailSystemSetting

        self.provider = SMTPProvider.objects.create(
            name="Global Settings SMTP",
            host="smtp.example.com",
            port=587,
            is_active=True,
        )

        self.setting = MailSystemSetting.objects.create(
            is_enabled=True,
        )

    def test_global_smtp_provider_can_be_saved(self):
        self.setting.default_provider = self.provider
        self.setting.save()
        self.setting.refresh_from_db()

        self.assertEqual(
            self.setting.default_provider_id,
            self.provider.pk,
        )

    def test_global_sender_details_can_be_saved(self):
        self.setting.default_sender_name = "Deepafy"
        self.setting.default_sender_email = "mail@deepafy.com"
        self.setting.save()
        self.setting.refresh_from_db()

        self.assertEqual(self.setting.default_sender_name, "Deepafy")
        self.assertEqual(
            self.setting.default_sender_email,
            "mail@deepafy.com",
        )

    def test_global_no_reply_email_can_be_saved(self):
        self.setting.default_no_reply_email = "no-reply@deepafy.com"
        self.setting.save()
        self.setting.refresh_from_db()

        self.assertEqual(
            self.setting.default_no_reply_email,
            "no-reply@deepafy.com",
        )

    def test_global_reply_to_email_can_be_saved(self):
        self.setting.default_reply_to_email = "help@deepafy.com"
        self.setting.save()
        self.setting.refresh_from_db()

        self.assertEqual(
            self.setting.default_reply_to_email,
            "help@deepafy.com",
        )
