from unittest.mock import patch

from django.test import TestCase

from mail_system.models import (
    MailCategory,
    MailLog,
    MailSystemSetting,
    SMTPProvider,
    MailTemplate,
)
from mail_system.services.sender import send_category_email
from mail_system.services.templates import render_mail_template


class CentralMailSenderTests(TestCase):
    def setUp(self):
        self.provider = SMTPProvider.objects.create(
            name="Test SMTP",
            host="smtp.example.com",
            port=587,
            username="",
            encrypted_password="",
            use_tls=True,
            use_ssl=False,
            is_active=True,
        )

        self.settings = MailSystemSetting.objects.create(
            is_enabled=True,
            default_provider=self.provider,
            default_sender_name="Deepafy",
            default_sender_email="mail@deepafy.com",
            default_no_reply_email="no-reply@deepafy.com",
        )

        self.category = MailCategory.objects.create(
            code="test-category",
            name="Test Category",
            sender_name="Deepafy Test",
            sender_email="test@deepafy.com",
            is_active=True,
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives.send")
    def test_email_sends_successfully(self, mock_send):
        mock_send.return_value = 1

        result = send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test Email",
            message="Test message",
        )

        self.assertEqual(result, {"sent": 1, "failed": 0})
        self.assertEqual(MailLog.objects.count(), 1)

        log = MailLog.objects.get()
        self.assertEqual(log.status, MailLog.Status.SENT)
        self.assertEqual(log.recipient, "user@example.com")
        self.assertEqual(log.provider_name, "Test SMTP")
        mock_send.assert_called_once()

    @patch(
        "mail_system.services.sender.EmailMultiAlternatives.send",
        side_effect=Exception("SMTP failure"),
    )
    def test_email_failure_is_logged(self, mock_send):
        result = send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test Email",
            message="Test message",
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})

        log = MailLog.objects.get()
        self.assertEqual(log.status, MailLog.Status.FAILED)
        self.assertIn("Email delivery failed", log.error_message)

    def test_disabled_mail_system_blocks_sending(self):
        self.settings.is_enabled = False
        self.settings.save()

        result = send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test Email",
            message="Test message",
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})
        self.assertEqual(
            MailLog.objects.get().status,
            MailLog.Status.FAILED,
        )

    def test_missing_smtp_provider_blocks_sending(self):
        self.settings.default_provider = None
        self.settings.save()

        result = send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test Email",
            message="Test message",
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})
        self.assertEqual(
            MailLog.objects.get().status,
            MailLog.Status.FAILED,
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives.send")
    def test_inactive_category_blocks_email(self, mock_send):
        self.category.is_active = False
        self.category.save()

        result = send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test Email",
            message="Test message",
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})
        self.assertEqual(
            MailLog.objects.get().status,
            MailLog.Status.FAILED,
        )
        mock_send.assert_not_called()

    @patch(
        "mail_system.services.sender.EmailMultiAlternatives.send",
        return_value=0,
    )
    def test_zero_send_count_is_logged_as_failed(self, mock_send):
        result = send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test Email",
            message="Test message",
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})

        log = MailLog.objects.get()
        self.assertEqual(log.status, MailLog.Status.FAILED)
        self.assertIn(
            "did not confirm delivery",
            log.error_message,
        )
        mock_send.assert_called_once()


    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_no_reply_category_sends_without_reply_to(self, mock_email):
        mock_email.return_value.send.return_value = 1
        self.category.reply_to_email = "category@deepafy.com"
        self.category.save()

        send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertIsNone(mock_email.call_args.kwargs["reply_to"])

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_allowed_replies_uses_category_reply_to(self, mock_email):
        mock_email.return_value.send.return_value = 1
        self.category.allow_replies = True
        self.category.reply_to_email = "category@deepafy.com"
        self.category.save()

        send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertEqual(
            mock_email.call_args.kwargs["reply_to"],
            ["category@deepafy.com"],
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_allowed_replies_falls_back_to_global_reply_to(self, mock_email):
        mock_email.return_value.send.return_value = 1
        self.category.allow_replies = True
        self.category.save()
        self.settings.default_reply_to_email = "global@deepafy.com"
        self.settings.save()

        send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertEqual(
            mock_email.call_args.kwargs["reply_to"],
            ["global@deepafy.com"],
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_allowed_replies_without_reply_addresses_uses_default(self, mock_email):
        mock_email.return_value.send.return_value = 1
        self.category.allow_replies = True
        self.category.save()

        send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertIsNone(mock_email.call_args.kwargs["reply_to"])


    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_no_reply_category_uses_global_no_reply_address(self, mock_email):
        mock_email.return_value.send.return_value = 1

        send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertEqual(
            mock_email.call_args.kwargs["from_email"],
            "Deepafy Test <no-reply@deepafy.com>",
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_reply_category_uses_category_sender_address(self, mock_email):
        mock_email.return_value.send.return_value = 1
        self.category.allow_replies = True
        self.category.save()

        send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertEqual(
            mock_email.call_args.kwargs["from_email"],
            "Deepafy Test <test@deepafy.com>",
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_missing_no_reply_address_blocks_sending(self, mock_email):
        self.settings.default_no_reply_email = ""
        self.settings.save()

        result = send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})
        self.assertEqual(
            MailLog.objects.get().status,
            MailLog.Status.FAILED,
        )
        mock_email.assert_not_called()

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_reply_category_falls_back_to_global_sender_name(self, mock_email):
        mock_email.return_value.send.return_value = 1
        self.category.allow_replies = True
        self.category.sender_name = ""
        self.category.save()

        send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertEqual(
            mock_email.call_args.kwargs["from_email"],
            "Deepafy <test@deepafy.com>",
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_reply_category_falls_back_to_global_sender_email(self, mock_email):
        mock_email.return_value.send.return_value = 1
        self.category.allow_replies = True
        self.category.sender_email = ""
        self.category.save()

        send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertEqual(
            mock_email.call_args.kwargs["from_email"],
            "Deepafy Test <mail@deepafy.com>",
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_missing_global_sender_email_blocks_reply_category(self, mock_email):
        self.category.allow_replies = True
        self.category.sender_email = ""
        self.category.save()
        self.settings.default_sender_email = ""
        self.settings.save()

        result = send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})
        self.assertEqual(
            MailLog.objects.get().status,
            MailLog.Status.FAILED,
        )
        self.assertEqual(
            MailLog.objects.get().error_message,
            "Sender email is not configured.",
        )
        mock_email.assert_not_called()

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_no_reply_category_uses_global_address_when_category_email_blank(self, mock_email):
        mock_email.return_value.send.return_value = 1
        self.category.sender_name = ""
        self.category.sender_email = ""
        self.category.save()

        send_category_email(
            category_code="test-category",
            recipient_list=["user@example.com"],
            subject="Test",
            message="Test",
        )

        self.assertEqual(
            mock_email.call_args.kwargs["from_email"],
            "Deepafy <no-reply@deepafy.com>",
        )


class MailTemplateRenderingTests(TestCase):
    def setUp(self):
        self.category = MailCategory.objects.create(
            code="template-test",
            name="Template Test",
            sender_name="Deepafy",
            sender_email="test@deepafy.com",
        )

        self.template = MailTemplate.objects.create(
            category=self.category,
            template_key="welcome-test",
            name="Welcome Test",
            subject="Welcome {{ user_name }}",
            text_body="Hello {{ user_name }}",
            html_body="<h1>Hello {{ user_name }}</h1>",
            is_active=True,
        )

    def test_subject_dynamic_variable_renders(self):
        result = render_mail_template(
            self.template,
            {"user_name": "Rahim"},
        )
        self.assertEqual(result["subject"], "Welcome Rahim")

    def test_text_body_dynamic_variable_renders(self):
        result = render_mail_template(
            self.template,
            {"user_name": "Rahim"},
        )
        self.assertEqual(result["text_body"], "Hello Rahim")

    def test_html_body_escapes_dynamic_content(self):
        result = render_mail_template(
            self.template,
            {"user_name": "<script>alert(1)</script>"},
        )
        self.assertIn("&lt;script&gt;", result["html_body"])
        self.assertNotIn("<script>", result["html_body"])

    def test_inactive_template_is_rejected(self):
        self.template.is_active = False
        self.template.save()

        with self.assertRaisesMessage(
            ValueError,
            "Email template is inactive.",
        ):
            render_mail_template(self.template, {"user_name": "Rahim"})

    def test_empty_template_fields_render_safely(self):
        self.template.subject = ""
        self.template.text_body = ""
        self.template.html_body = ""
        self.template.save()

        result = render_mail_template(self.template, {})
        self.assertEqual(result["subject"], "")
        self.assertEqual(result["text_body"], "")
        self.assertEqual(result["html_body"], "")



class MailTemplateSenderIntegrationTests(TestCase):
    def setUp(self):
        self.provider = SMTPProvider.objects.create(
            name="Template Test SMTP",
            host="smtp.example.com",
            port=587,
            is_active=True,
        )

        MailSystemSetting.objects.create(
            is_enabled=True,
            default_provider=self.provider,
            default_sender_name="Deepafy",
            default_sender_email="mail@deepafy.com",
            default_no_reply_email="no-reply@deepafy.com",
        )

        self.category = MailCategory.objects.create(
            code="integration-test",
            name="Integration Test",
            sender_name="Deepafy",
            sender_email="mail@deepafy.com",
            is_active=True,
        )

        self.template = MailTemplate.objects.create(
            category=self.category,
            template_key="integration-welcome",
            name="Integration Welcome",
            subject="Welcome {{ user_name }}",
            text_body="Hello {{ user_name }}",
            html_body="<h1>Hello {{ user_name }}</h1>",
            is_active=True,
        )

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_template_key_sends_rendered_email(self, mock_email_class):
        mock_email_class.return_value.send.return_value = 1

        result = send_category_email(
            category_code="integration-test",
            recipient_list=["user@example.com"],
            template_key="integration-welcome",
            context={"user_name": "Rahim"},
        )

        self.assertEqual(result, {"sent": 1, "failed": 0})

        email_kwargs = mock_email_class.call_args.kwargs
        self.assertEqual(email_kwargs["subject"], "Welcome Rahim")
        self.assertEqual(email_kwargs["body"], "Hello Rahim")

        email = mock_email_class.return_value
        email.attach_alternative.assert_called_once_with(
            "<h1>Hello Rahim</h1>",
            "text/html",
        )

        log = MailLog.objects.get()
        self.assertEqual(log.template, self.template)
        self.assertEqual(log.status, MailLog.Status.SENT)

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_inactive_template_blocks_sending(self, mock_email_class):
        self.template.is_active = False
        self.template.save()

        result = send_category_email(
            category_code="integration-test",
            recipient_list=["user@example.com"],
            template_key="integration-welcome",
            context={"user_name": "Rahim"},
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})
        self.assertEqual(
            MailLog.objects.get().status,
            MailLog.Status.FAILED,
        )
        mock_email_class.assert_not_called()

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_unknown_template_key_blocks_sending(self, mock_email_class):
        result = send_category_email(
            category_code="integration-test",
            recipient_list=["user@example.com"],
            template_key="unknown-template",
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})
        self.assertEqual(
            MailLog.objects.get().status,
            MailLog.Status.FAILED,
        )
        mock_email_class.assert_not_called()

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_template_from_another_category_is_rejected(
        self,
        mock_email_class,
    ):
        another_category = MailCategory.objects.create(
            code="another-category",
            name="Another Category",
            sender_name="Deepafy",
            sender_email="mail@deepafy.com",
        )

        another_template = MailTemplate.objects.create(
            category=another_category,
            template_key="another-template",
            name="Another Template",
            subject="Another Subject",
            text_body="Another Body",
            is_active=True,
        )

        result = send_category_email(
            category_code="integration-test",
            recipient_list=["user@example.com"],
            template=another_template,
        )

        self.assertEqual(result, {"sent": 0, "failed": 1})
        self.assertEqual(
            MailLog.objects.get().status,
            MailLog.Status.FAILED,
        )
        mock_email_class.assert_not_called()

    @patch("mail_system.services.sender.EmailMultiAlternatives")
    def test_template_html_dynamic_content_is_escaped(
        self,
        mock_email_class,
    ):
        mock_email_class.return_value.send.return_value = 1

        send_category_email(
            category_code="integration-test",
            recipient_list=["user@example.com"],
            template_key="integration-welcome",
            context={"user_name": "<script>alert(1)</script>"},
        )

        email = mock_email_class.return_value
        html_body = email.attach_alternative.call_args.args[0]

        self.assertIn("&lt;script&gt;", html_body)
        self.assertNotIn("<script>", html_body)
