import logging
from email.utils import formataddr

from django.core.mail import EmailMultiAlternatives
from django.core.mail.backends.smtp import EmailBackend

from mail_system.models import (
    MailCategory,
    MailLog,
    MailSystemSetting,
    MailTemplate,
)

from .encryption import decrypt_smtp_password
from .templates import render_mail_template


logger = logging.getLogger(__name__)


def send_category_email(
    category_code,
    recipient_list,
    subject=None,
    message=None,
    html_message=None,
    template=None,
    template_key=None,
    context=None,
):
    result = {"sent": 0, "failed": 0}

    recipients = list(dict.fromkeys(
        email.strip().lower()
        for email in recipient_list
        if email and email.strip()
    ))

    if not recipients:
        return result

    context = context or {}

    try:
        category = MailCategory.objects.get(code=category_code)
    except MailCategory.DoesNotExist:
        category = None

    template_error = ""

    if template_key:
        try:
            template = MailTemplate.objects.get(
                template_key=template_key,
                category=category,
            )
        except MailTemplate.DoesNotExist:
            template_error = "Email template is unavailable."

    if template:
        if template.category_id != getattr(category, "pk", None):
            template_error = "Email template category does not match."

        elif not template.is_active:
            template_error = "Email template is inactive."

        else:
            try:
                rendered = render_mail_template(template, context)
                subject = rendered["subject"]
                message = rendered["text_body"]
                html_message = rendered["html_body"] or None
            except Exception as exc:
                logger.error(
                    "Email template rendering failed for template ID %s. Error type: %s",
                    template.pk,
                    type(exc).__name__,
                )
                template_error = "Email template rendering failed."

    if not template and not template_key and (
        subject is None or message is None
    ):
        template_error = "Email subject and message are required."

    mail_settings = MailSystemSetting.objects.filter(pk=1).first()

    provider = (
        mail_settings.default_provider
        if mail_settings else None
    )

    sender_name = (
        category.sender_name if category else ""
    ) or (
        mail_settings.default_sender_name if mail_settings else ""
    )

    sender_email = ""

    if category and mail_settings:
        if category.allow_replies:
            sender_email = (
                category.sender_email
                or mail_settings.default_sender_email
            )
        else:
            sender_email = mail_settings.default_no_reply_email

    reply_to = None

    if category and category.allow_replies:
        reply_to_email = (
            category.reply_to_email
            or (
                mail_settings.default_reply_to_email
                if mail_settings else ""
            )
        )
        reply_to = [reply_to_email] if reply_to_email else None

    configuration_error = template_error

    if not configuration_error and (not category or not category.is_active):
        configuration_error = "Email category is unavailable."

    elif not mail_settings or not mail_settings.is_enabled:
        configuration_error = "Central Mail System is disabled."

    elif not provider or not provider.is_active:
        configuration_error = "No active SMTP provider is configured."

    elif not sender_email:
        configuration_error = (
            "No-Reply sender email is not configured."
            if category and not category.allow_replies
            else "Sender email is not configured."
        )

    connection = None

    if not configuration_error:
        try:
            password = decrypt_smtp_password(
                provider.encrypted_password
            )

            if provider.username and not password:
                raise ValueError("SMTP credentials are incomplete.")

            connection = EmailBackend(
                host=provider.host,
                port=provider.port,
                username=provider.username or None,
                password=password or None,
                use_tls=provider.use_tls,
                use_ssl=provider.use_ssl,
                timeout=provider.timeout_seconds,
                fail_silently=False,
            )
        except Exception as exc:
            logger.error(
                "Central Mail SMTP configuration failed. Error type: %s",
                type(exc).__name__,
            )
            configuration_error = "SMTP configuration failed."

    for recipient in recipients:
        log = MailLog.objects.create(
            category=category,
            template=template,
            recipient=recipient,
            subject=subject or "Email not sent",
            status=MailLog.Status.PENDING,
            provider_name=provider.name if provider else "",
            attempt_count=0,
        )

        if configuration_error:
            log.mark_failed(configuration_error)
            result["failed"] += 1
            continue

        try:
            email = EmailMultiAlternatives(
                subject=subject,
                body=message,
                from_email=formataddr(
                    (sender_name, sender_email)
                ),
                to=[recipient],
                reply_to=reply_to,
                connection=connection,
            )

            if html_message:
                email.attach_alternative(
                    html_message,
                    "text/html",
                )

            log.attempt_count = 1
            log.save(update_fields=["attempt_count", "updated_at"])

            sent_count = email.send(fail_silently=False)

            if sent_count == 1:
                log.mark_sent(provider.name)
                result["sent"] += 1
            else:
                log.mark_failed(
                    "Email backend did not confirm delivery."
                )
                result["failed"] += 1

        except Exception as exc:
            logger.error(
                "Central Mail delivery failed for log ID %s. Error type: %s",
                log.pk,
                type(exc).__name__,
            )
            log.mark_failed(
                "Email delivery failed. Check server logs."
            )
            result["failed"] += 1

    if connection:
        try:
            connection.close()
        except Exception as exc:
            logger.error(
                "SMTP connection close failed. Error type: %s",
                type(exc).__name__,
            )

    return result
