import logging

from django.core.mail.backends.smtp import EmailBackend

from .encryption import decrypt_smtp_password


logger = logging.getLogger(__name__)


def test_smtp_connection(provider):
    if not provider.is_active:
        return False, "SMTP Provider is inactive."

    try:
        password = decrypt_smtp_password(
            provider.encrypted_password
        )

        if provider.username and not password:
            return False, "SMTP password is not configured."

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

        connection.open()
        connection.close()

        return True, "SMTP connection and authentication successful."

    except Exception as exc:
        logger.error(
            "SMTP connection test failed for provider ID %s. Error type: %s",
            provider.pk,
            type(exc).__name__,
        )
        return False, "SMTP connection failed. Check server settings and credentials."
