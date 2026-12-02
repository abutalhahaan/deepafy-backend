from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def get_fernet():
    key = getattr(settings, "MAIL_ENCRYPTION_KEY", None)

    if not key:
        raise RuntimeError("MAIL_ENCRYPTION_KEY is not configured.")

    try:
        return Fernet(key.encode())
    except (TypeError, ValueError):
        raise RuntimeError("MAIL_ENCRYPTION_KEY is invalid.")


def encrypt_smtp_password(password):
    if not password:
        return ""

    return get_fernet().encrypt(password.encode()).decode()


def decrypt_smtp_password(encrypted_password):
    if not encrypted_password:
        return ""

    try:
        return get_fernet().decrypt(
            encrypted_password.encode()
        ).decode()
    except (InvalidToken, ValueError, TypeError):
        raise ValueError("Unable to decrypt SMTP password.")
