import hashlib
import json
import logging
import secrets

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password, check_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .models import PasswordResetOTP, UserIdentity
from .serializers import (
    ForgotPasswordSerializer,
    VerifyOTPSerializer,
    VerifyResetLocationSerializer,
    VerifyResetTwoFactorSerializer,
    ResetPasswordSerializer,
)

from security.models import SecurityProfile, SecurityPreference
from security.trusted_location import verify_trusted_location
from security.password_login import reset_password_login_attempts
from security.password_views import send_password_change_alert
from security.two_factor import (
    get_active_totp_method,
    decrypt_totp_secret,
    verify_and_consume_totp_code,
    consume_recovery_code,
    check_two_factor_lockout,
    register_failed_two_factor_attempt,
    reset_two_factor_attempts,
)


logger = logging.getLogger(__name__)

OTP_TTL_MINUTES = 10
OTP_MAX_ATTEMPTS = 3
OTP_LOCKOUT_MINUTES = 2
CHALLENGE_TTL_MINUTES = 5
RESET_TOKEN_TTL_MINUTES = 5


def _token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _read_json(request):
    try:
        return json.loads(request.body or "{}"), None
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, JsonResponse({"detail": "Invalid JSON."}, status=400)


def _security_records(identity):
    profile, _ = SecurityProfile.objects.get_or_create(identity=identity)
    preference, _ = SecurityPreference.objects.get_or_create(profile=profile)
    return profile, preference


def _issue_challenge(record, stage, minutes=CHALLENGE_TTL_MINUTES):
    raw_token = secrets.token_urlsafe(32)

    record.challenge_token_hash = _token_hash(raw_token)
    record.challenge_token_expires_at = (
        timezone.now() + timedelta(minutes=minutes)
    )
    record.challenge_stage = stage
    record.reset_token_hash = ""
    record.reset_token_expires_at = None
    record.reset_token_used_at = None

    record.save(update_fields=[
        "challenge_token_hash",
        "challenge_token_expires_at",
        "challenge_stage",
        "reset_token_hash",
        "reset_token_expires_at",
        "reset_token_used_at",
    ])

    return raw_token


def _issue_reset_token(record):
    raw_token = secrets.token_urlsafe(32)

    record.reset_token_hash = _token_hash(raw_token)
    record.reset_token_expires_at = (
        timezone.now() + timedelta(minutes=RESET_TOKEN_TTL_MINUTES)
    )
    record.reset_token_used_at = None
    record.challenge_token_hash = ""
    record.challenge_token_expires_at = None
    record.challenge_stage = "reset_ready"

    record.save(update_fields=[
        "reset_token_hash",
        "reset_token_expires_at",
        "reset_token_used_at",
        "challenge_token_hash",
        "challenge_token_expires_at",
        "challenge_stage",
    ])

    return raw_token


def _required_verification_step(record):
    profile, preference = _security_records(record.identity)
    profile = SecurityProfile.objects.select_for_update().get(pk=profile.pk)
    preference = SecurityPreference.objects.select_for_update().get(
        pk=preference.pk
    )

    if (
        preference.trusted_location_enabled
        and not record.trusted_location_verified
    ):
        return {
            "next_step": "trusted_location",
            "challenge_token": _issue_challenge(record, "location"),
            "expires_in": CHALLENGE_TTL_MINUTES * 60,
        }

    if profile.two_factor_enabled and not record.two_factor_verified:
        return {
            "next_step": "two_factor",
            "challenge_token": _issue_challenge(record, "two_factor"),
            "expires_in": CHALLENGE_TTL_MINUTES * 60,
            "methods": ["totp", "recovery_code"],
        }

    return None


def _next_verification_step(record):
    required_step = _required_verification_step(record)

    if required_step is not None:
        return required_step

    return {
        "next_step": "reset_password",
        "reset_token": _issue_reset_token(record),
        "expires_in": RESET_TOKEN_TTL_MINUTES * 60,
    }

def _get_challenge(token, stage):
    if not isinstance(token, str) or not token.strip():
        return None

    return PasswordResetOTP.objects.select_for_update().filter(
        challenge_token_hash=_token_hash(token.strip()),
        challenge_stage=stage,
        challenge_token_expires_at__gt=timezone.now(),
    ).order_by("-created_at").first()


def _send_password_reset_otp(identity, otp):
    profile = SecurityProfile.objects.filter(identity=identity).first()
    recipients = []

    primary_email = (identity.email or "").strip()

    if identity.is_email_verified and primary_email:
        recipients.append(primary_email)

    recovery_email = (
        (profile.recovery_email or "").strip() if profile else ""
    )

    if recovery_email and recovery_email.lower() not in {
        email.lower() for email in recipients
    }:
        recipients.append(recovery_email)

    for recipient in recipients:
        try:
            sent = send_mail(
                subject="Deepafy Password Reset Verification Code",
                message=(
                    f"Your Deepafy password reset verification code is: {otp}\n\n"
                    "This code expires in 10 minutes and can only be used once.\n"
                    "If you did not request this, you can ignore this email.\n\n"
                    "Never share this code with anyone."
                ),
                from_email=(
                    settings.DEFAULT_FROM_EMAIL or settings.EMAIL_HOST_USER
                ),
                recipient_list=[recipient],
                fail_silently=False,
            )

            if sent == 1:
                return True

        except Exception:
            logger.exception(
                "Unable to send password reset OTP for identity ID %s.",
                identity.pk,
            )

    return False


@csrf_exempt
@require_http_methods(["POST"])
def forgot_password(request):
    data, error = _read_json(request)
    if error:
        return error

    serializer = ForgotPasswordSerializer(data=data)

    if not serializer.is_valid():
        return JsonResponse(
            {"errors": serializer.errors},
            status=400,
        )

    identifier = serializer.validated_data["identifier"].strip()

    # A fake token keeps the response shape consistent for unknown accounts.
    response_token = secrets.token_urlsafe(32)

    identity = UserIdentity.objects.filter(
        Q(username=identifier)
        | Q(email__iexact=identifier)
        | Q(mobile_number=identifier)
    ).first()

    if identity is not None:
        otp = str(secrets.randbelow(900000) + 100000)
        now = timezone.now()

        record = None

        with transaction.atomic():
            UserIdentity.objects.select_for_update().get(pk=identity.pk)

            active_lockout = PasswordResetOTP.objects.select_for_update().filter(
                identity=identity,
                locked_until__gt=now,
                is_used=False,
            ).first()

            if active_lockout is None:
                PasswordResetOTP.objects.filter(
                    identity=identity,
                ).update(
                    is_used=True,
                    is_verified=False,
                    otp_hash="",
                    challenge_token_hash="",
                    challenge_token_expires_at=None,
                    challenge_stage="",
                    reset_token_hash="",
                    reset_token_expires_at=None,
                    reset_token_used_at=now,
                )

                record = PasswordResetOTP.objects.create(
                    identity=identity,
                    otp="",
                    otp_hash=make_password(otp),
                    expires_at=now + timedelta(minutes=OTP_TTL_MINUTES),
                    is_used=False,
                    is_verified=False,
                    challenge_token_hash=_token_hash(response_token),
                    challenge_token_expires_at=(
                        now + timedelta(minutes=OTP_TTL_MINUTES)
                    ),
                    challenge_stage="email_otp",
                )

        if record is not None:
            if not _send_password_reset_otp(identity, otp):
                if settings.DEBUG:
                    logger.warning(
                        "DEV ONLY - Password Reset OTP for identity ID %s: %s",
                        identity.pk,
                        otp,
                    )
                else:
                    record.is_used = True
                    record.challenge_token_hash = ""
                    record.challenge_token_expires_at = None
                    record.challenge_stage = ""
                    record.save(update_fields=[
                        "is_used",
                        "challenge_token_hash",
                        "challenge_token_expires_at",
                        "challenge_stage",
                    ])
                    response_token = secrets.token_urlsafe(32)

    return JsonResponse(
        {
            "message": (
                "If an account matches the information provided, "
                "a verification code will be sent to its verified email."
            ),
            "challenge_token": response_token,
            "expires_in": OTP_TTL_MINUTES * 60,
        },
        status=200,
    )


@csrf_exempt
@require_http_methods(["POST"])
def verify_otp(request):
    data, error = _read_json(request)
    if error:
        return error

    serializer = VerifyOTPSerializer(data=data)

    if not serializer.is_valid():
        return JsonResponse(
            {"errors": serializer.errors},
            status=400,
        )

    token = serializer.validated_data["challenge_token"]
    otp = serializer.validated_data["otp"]

    with transaction.atomic():
        record = _get_challenge(token, "email_otp")

        if record is None or record.is_used:
            return JsonResponse(
                {"detail": "Invalid or expired verification challenge."},
                status=400,
            )

        now = timezone.now()

        if record.locked_until and record.locked_until > now:
            return JsonResponse(
                {"detail": "Too many incorrect attempts. Try again later."},
                status=429,
            )

        if record.locked_until and record.locked_until <= now:
            record.failed_attempts = 0
            record.locked_until = None
            record.save(update_fields=["failed_attempts", "locked_until"])

        if record.expires_at <= now:
            record.is_used = True
            record.challenge_token_hash = ""
            record.challenge_token_expires_at = None
            record.challenge_stage = ""
            record.save(update_fields=[
                "is_used",
                "challenge_token_hash",
                "challenge_token_expires_at",
                "challenge_stage",
            ])

            return JsonResponse(
                {"detail": "OTP has expired."},
                status=400,
            )

        if not check_password(otp, record.otp_hash):
            record.failed_attempts += 1
            update_fields = ["failed_attempts"]

            if record.failed_attempts >= OTP_MAX_ATTEMPTS:
                record.locked_until = now + timedelta(
                    minutes=OTP_LOCKOUT_MINUTES
                )
                update_fields.append("locked_until")

            record.save(update_fields=update_fields)

            if record.locked_until and record.locked_until > now:
                return JsonResponse(
                    {"detail": "Too many incorrect attempts. Try again later."},
                    status=429,
                )

            return JsonResponse(
                {"detail": "Invalid OTP."},
                status=400,
            )

        record.is_used = True
        record.is_verified = True
        record.otp_hash = ""
        record.failed_attempts = 0
        record.locked_until = None
        record.save(update_fields=[
            "is_used",
            "is_verified",
            "otp_hash",
            "failed_attempts",
            "locked_until",
        ])

        result = _next_verification_step(record)

    return JsonResponse(
        {
            "message": "Email OTP verified successfully.",
            **result,
        },
        status=200,
    )


@csrf_exempt
@require_http_methods(["POST"])
def verify_reset_location(request):
    data, error = _read_json(request)
    if error:
        return error

    serializer = VerifyResetLocationSerializer(data=data)

    if not serializer.is_valid():
        return JsonResponse(
            {"errors": serializer.errors},
            status=400,
        )

    values = serializer.validated_data

    with transaction.atomic():
        record = _get_challenge(
            values["challenge_token"],
            "location",
        )

        if record is None or not record.is_verified:
            return JsonResponse(
                {"detail": "Invalid or expired verification challenge."},
                status=400,
            )

        profile, preference = _security_records(record.identity)
        preference = SecurityPreference.objects.select_for_update().get(
            pk=preference.pk
        )

        if (
            preference.trusted_location_enabled
            and not record.trusted_location_verified
        ):
            result = verify_trusted_location(
                record.identity,
                values["latitude"],
                values["longitude"],
                values["accuracy_meters"],
            )

            if not result["verified"]:
                return JsonResponse(
                    {
                        "detail": (
                            "Trusted Location verification failed. "
                            "Password reset cannot continue."
                        ),
                        "reason": result["reason"],
                    },
                    status=403,
                )

            record.trusted_location_verified = True
            record.save(update_fields=["trusted_location_verified"])

        result_data = _next_verification_step(record)

    return JsonResponse(
        {
            "message": "Location verification step completed.",
            **result_data,
        },
        status=200,
    )

def verify_reset_two_factor(request):
    data, error = _read_json(request)
    if error:
        return error

    serializer = VerifyResetTwoFactorSerializer(data=data)

    if not serializer.is_valid():
        return JsonResponse(
            {"errors": serializer.errors},
            status=400,
        )

    values = serializer.validated_data

    with transaction.atomic():
        record = _get_challenge(
            values["challenge_token"],
            "two_factor",
        )

        if record is None or not record.is_verified:
            return JsonResponse(
                {"detail": "Invalid or expired verification challenge."},
                status=400,
            )

        profile, _ = _security_records(record.identity)
        profile = SecurityProfile.objects.select_for_update().get(
            pk=profile.pk
        )

        if profile.two_factor_enabled and not record.two_factor_verified:
            locked, locked_until = check_two_factor_lockout(profile)

            if locked:
                return JsonResponse(
                    {
                        "detail": (
                            "Too many failed verification attempts. "
                            "Try again after 2 minutes."
                        ),
                        "locked_until": locked_until.isoformat(),
                    },
                    status=429,
                )

            verified = False

            try:
                if values["method"] == "totp":
                    method = get_active_totp_method(profile)

                    if not method or not method.encrypted_secret:
                        return JsonResponse(
                            {
                                "detail": (
                                    "Two-factor authentication is enabled "
                                    "but is not properly configured."
                                ),
                                "code": "two_factor_configuration_error",
                            },
                            status=403,
                        )

                    secret = decrypt_totp_secret(method.encrypted_secret)

                    verified = verify_and_consume_totp_code(
                        method,
                        secret,
                        values["code"],
                    )

                elif values["method"] == "recovery_code":
                    verified = consume_recovery_code(
                        profile,
                        values["code"],
                    )

            except ValueError:
                verified = False

            if not verified:
                locked, locked_until = register_failed_two_factor_attempt(
                    profile,
                )

                response_data = {
                    "detail": "Two-factor verification failed."
                }

                if locked:
                    response_data["locked_until"] = locked_until.isoformat()

                return JsonResponse(
                    response_data,
                    status=429 if locked else 400,
                )

            record.two_factor_verified = True
            record.save(update_fields=["two_factor_verified"])
            reset_two_factor_attempts(profile)

        result_data = _next_verification_step(record)

    return JsonResponse(
        {
            "message": "Two-factor verification step completed.",
            **result_data,
        },
        status=200,
    )

@csrf_exempt
@require_http_methods(["POST"])
def reset_password(request):
    data, error = _read_json(request)
    if error:
        return error

    serializer = ResetPasswordSerializer(data=data)

    if not serializer.is_valid():
        return JsonResponse(
            {"errors": serializer.errors},
            status=400,
        )

    values = serializer.validated_data
    reset_token = values["reset_token"]
    new_password = values["new_password"]
    recovery_email = ""

    with transaction.atomic():
        record = PasswordResetOTP.objects.select_for_update().filter(
            reset_token_hash=_token_hash(reset_token),
            reset_token_used_at__isnull=True,
            reset_token_expires_at__gt=timezone.now(),
            challenge_stage="reset_ready",
            is_verified=True,
            is_used=True,
        ).order_by("-created_at").first()

        if record is None:
            return JsonResponse(
                {"detail": "Invalid, expired, or already used reset token."},
                status=400,
            )

        identity = UserIdentity.objects.select_for_update().get(
            pk=record.identity_id,
        )

        required_step = _required_verification_step(record)

        if required_step is not None:
            return JsonResponse(
                {
                    "message": "Additional security verification is required.",
                    **required_step,
                },
                status=200,
            )

        if identity.check_password(new_password):
            return JsonResponse(
                {
                    "detail": (
                        "New password must be different "
                        "from the current password."
                    )
                },
                status=400,
            )

        try:
            validate_password(new_password, user=identity)
        except ValidationError as exc:
            return JsonResponse(
                {"detail": list(exc.messages)},
                status=400,
            )

        profile, _ = SecurityProfile.objects.get_or_create(
            identity=identity,
        )

        profile = SecurityProfile.objects.select_for_update().get(
            pk=profile.pk,
        )

        identity.set_password(new_password)
        identity.save(update_fields=["password"])

        profile.token_version += 1
        profile.password_changed_at = timezone.now()
        profile.save(update_fields=[
            "token_version",
            "password_changed_at",
            "updated_at",
        ])

        reset_password_login_attempts(profile)
        recovery_email = profile.recovery_email

        now = timezone.now()
        PasswordResetOTP.objects.filter(identity=identity).update(
            otp="",
            otp_hash="",
            is_used=True,
            is_verified=False,
            challenge_token_hash="",
            challenge_token_expires_at=None,
            challenge_stage="",
            reset_token_hash="",
            reset_token_expires_at=None,
            reset_token_used_at=now,
        )

    send_password_change_alert(
        identity,
        recovery_email,
    )

    return JsonResponse(
        {
            "message": (
                "Password reset successfully. "
                "All previous sessions have been revoked. "
                "Please log in again."
            )
        },
        status=200,
    )
