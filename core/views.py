import re
from django.db import models, transaction
from django.db.models import Prefetch
from django.core.exceptions import ValidationError
import uuid

from rest_framework.decorators import api_view, permission_classes, authentication_classes
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import (
    FeatureAccessControl,
    UserFeatureTrial,
    UserPremiumSubscription,
    PremiumPackage,
    PersonalFontStyle,
    UserFontFavorite,
    MessagingAppearance,
    Dmail,
    DmailMailbox,
    MessageConversation,
    Message,
    Calendar,
    CalendarCountry,
    UserCalendarFavorite,
    AnimationGlobalSetting,
    AnimationAccountSetting,
    AnimationUserPreference,
    UserLanguagePreference,
    UserFontPreference,
)
from core.services.feature_access import get_current_feature, get_feature_access, start_feature_trial_for_user
from core.services.image_processor import process_image
from core.animation_registry.registry import get_all_animations
from core.services.animation import (
    resolve_animation_settings,
    validate_animation_settings,
    validate_component_overrides,
)
from identity.permissions import get_authenticated_identity
from identity.workspace_context import resolve_active_workspace
from notifications.services import create_notification





def _serialize_dmail_files(item):
    return [
        {
            "id": attachment.id,
            "name": attachment.original_name,
            "size": attachment.file_size,
            "content_type": attachment.content_type,
            "file_url": f"/api/core/dmail-files/{attachment.id}/",
        }
        for attachment in item.file_attachments.all()
    ]


def _validate_dmail_files(request):
    files = request.FILES.getlist("files")

    if len(files) > 10:
        return files, "Maximum 10 files are allowed."

    for uploaded in files:
        if uploaded.size > 25 * 1024 * 1024:
            return files, "Each file must be within 25 MB."

        if len(uploaded.name) > 255:
            return files, "File name is too long."

    return files, None


def _save_dmail_files(dmail, files):
    from core.models import DmailFileAttachment
    from pathlib import PurePath

    for uploaded in files:
        name = PurePath(
            uploaded.name.replace(chr(92), "/")
        ).name

        DmailFileAttachment.objects.create(
            dmail=dmail,
            file=uploaded,
            original_name=name,
            content_type=uploaded.content_type or "",
            file_size=uploaded.size,
        )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_file_download(request, attachment_id):
    from django.http import FileResponse
    from core.models import DmailFileAttachment

    identity = get_authenticated_identity(request)
    account, error = resolve_active_workspace(request)

    if error:
        return error

    if not identity or not account:
        return Response(status=403)

    attachment = (
        DmailFileAttachment.objects
        .filter(
            id=attachment_id,
            dmail__mailboxes__user=identity,
            dmail__mailboxes__account_type=account.account_type,
        )
        .distinct()
        .first()
    )

    if attachment is None:
        return Response(status=404)

    try:
        response = FileResponse(
            attachment.file.open("rb"),
            as_attachment=True,
            filename=attachment.original_name,
            content_type="application/octet-stream",
        )
    except (FileNotFoundError, OSError):
        return Response(status=404)

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"

    return response


def _dmail_mailbox_gallery_attachment_prefetch(account):
    return Prefetch(
        "dmail__gallery_attachments",
        queryset=_gallery_attachment_prefetch(account).queryset,
        to_attr="visible_gallery_attachments",
    )


def _gallery_attachment_prefetch(account):
    from django.db.models import Prefetch, Q
    from core.models import GalleryAttachment

    return Prefetch(
        "gallery_attachments",
        queryset=GalleryAttachment.objects.filter(
            Q(sender_account=account)
            | Q(recipient_account=account)
        ).order_by("id"),
        to_attr="visible_gallery_attachments",
    )


def _serialize_gallery_attachments(item):
    return [
        {
            "id": attachment.id,
            "photo_id": attachment.photo_id,
            "file_url": (
                f"/api/core/messaging/attachments/"
                f"{attachment.id}/file/"
            ),
        }
        for attachment in item.visible_gallery_attachments
    ]


def _resolve_dmail_mailbox_account_type(receiver, sender_account_type):
    from identity.models import AccountType

    active_types = list(
        AccountType.objects.filter(
            identity=receiver,
            is_active=True,
        ).values_list("account_type", flat=True)
    )

    if sender_account_type in active_types:
        return sender_account_type, None
    if len(active_types) == 1:
        return active_types[0], None
    if not active_types:
        return None, "Receiver has no active account."
    return None, "Receiver has multiple active accounts; account context is ambiguous."



@api_view(["GET"])
@permission_classes([AllowAny])
def personal_font_styles(request):
    fonts = PersonalFontStyle.objects.filter(is_enabled=True).order_by("display_order", "font_name")
    return Response({
        "success": True,
        "fonts": [
            {
                "font_key": font.font_key,
                "font_name": font.font_name,
                "font_family": font.font_family,
                "font_source": font.font_source,
                "local_font_file": request.build_absolute_uri(font.local_font_file.url) if font.local_font_file else "",
                "font_weights": font.font_weights,
                "language_support": font.language_support,
                "category": font.category,
                "access_level": font.access_level,
                "is_enabled": font.is_enabled,
                "display_order": font.display_order,
            }
            for font in fonts
        ],
    })


@api_view(["GET", "POST", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def personal_font_favorites(request, personal_account_id):
    from identity.permissions import get_authenticated_personal_account_by_id

    personal_account, error_response = get_authenticated_personal_account_by_id(
        request, personal_account_id
    )
    if error_response is not None:
        return error_response

    if request.method == "GET":
        favorites = (
            UserFontFavorite.objects
            .filter(personal_account=personal_account, font__is_enabled=True)
            .select_related("font")
            .order_by("created_at", "id")
        )
        return Response({
            "success": True,
            "max_favorites": 6,
            "fonts": [
                {
                    "font_key": favorite.font.font_key,
                    "font_name": favorite.font.font_name,
                    "display_order": index,
                }
                for index, favorite in enumerate(favorites, start=1)
            ],
        })

    font_key = request.data.get("font_key")
    if not font_key:
        return Response({"success": False, "detail": "font_key is required."}, status=400)

    try:
        font = PersonalFontStyle.objects.get(font_key=font_key, is_enabled=True)
    except PersonalFontStyle.DoesNotExist:
        return Response({"success": False, "detail": "Font not found."}, status=404)

    if request.method == "POST":
        if UserFontFavorite.objects.filter(
            personal_account=personal_account, font=font
        ).exists():
            return Response({"success": True, "already_favorite": True})

        if UserFontFavorite.objects.filter(personal_account=personal_account).count() >= 6:
            return Response(
                {"success": False, "detail": "You can favorite up to 6 fonts."},
                status=400,
            )

        UserFontFavorite.objects.create(
            personal_account=personal_account,
            font=font,
        )
        return Response({"success": True}, status=201)

    deleted, _ = UserFontFavorite.objects.filter(
        personal_account=personal_account,
        font=font,
    ).delete()

    return Response({"success": True, "removed": deleted > 0})


@api_view(["GET"])
@permission_classes([AllowAny])
def calendar_list(request):
    country_code = request.query_params.get("country")

    calendars = Calendar.objects.filter(
        is_enabled=True
    ).order_by("display_order", "name")

    if country_code:
        calendars = calendars.filter(
            country_settings__country__code=country_code,
            country_settings__is_enabled=True,
        ).distinct()

    return Response({
        "success": True,
        "calendars": [
            {
                "id": calendar.id,
                "code": calendar.code,
                "name": calendar.name,
                "native_name": calendar.native_name,
                "icon": calendar.icon,
                "description": calendar.description,
                "conversion_method": calendar.conversion_method,
                "is_default": calendar.is_default,
                "allow_favorite": calendar.allow_favorite,
                "display_order": calendar.display_order,
            }
            for calendar in calendars
        ],
    })


@api_view(["GET", "POST", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def calendar_favorites(request):
    user = request.user

    if request.method == "GET":
        favorites = (
            UserCalendarFavorite.objects
            .filter(
                user=user,
                calendar__is_enabled=True,
            )
            .select_related("calendar")
            .order_by("created_at", "id")
        )

        return Response({
            "success": True,
            "max_favorites": 5,
            "calendars": [
                {
                    "id": favorite.calendar.id,
                    "code": favorite.calendar.code,
                    "name": favorite.calendar.name,
                    "native_name": favorite.calendar.native_name,
                    "icon": favorite.calendar.icon,
                    "display_order": index,
                }
                for index, favorite in enumerate(favorites, start=1)
            ],
        })

    calendar_code = request.data.get("calendar_code")

    if not calendar_code:
        return Response(
            {
                "success": False,
                "detail": "calendar_code is required.",
            },
            status=400,
        )

    try:
        calendar = Calendar.objects.get(
            code=calendar_code,
            is_enabled=True,
        )
    except Calendar.DoesNotExist:
        return Response(
            {
                "success": False,
                "detail": "Calendar not found or disabled.",
            },
            status=404,
        )

    if request.method == "POST":
        if not calendar.allow_favorite:
            return Response(
                {
                    "success": False,
                    "detail": "This calendar cannot be favorited.",
                },
                status=400,
            )

        existing = UserCalendarFavorite.objects.filter(
            user=user,
            calendar=calendar,
        ).exists()

        if existing:
            return Response({
                "success": True,
                "already_favorite": True,
            })

        favorite_count = UserCalendarFavorite.objects.filter(
            user=user,
            calendar__is_enabled=True,
        ).count()

        if favorite_count >= 5:
            return Response(
                {
                    "success": False,
                    "detail": "You can favorite up to 5 calendars.",
                    "max_favorites": 5,
                },
                status=400,
            )

        UserCalendarFavorite.objects.create(
            user=user,
            calendar=calendar,
        )

        return Response(
            {
                "success": True,
                "favorite": True,
                "max_favorites": 5,
            },
            status=201,
        )

    deleted, _ = UserCalendarFavorite.objects.filter(
        user=user,
        calendar=calendar,
    ).delete()

    return Response({
        "success": True,
        "removed": deleted > 0,
    })


@api_view(["GET"])
@permission_classes([AllowAny])
def feature_access_controls(request):
    features = FeatureAccessControl.objects.filter(is_enabled=True).values(
        "feature_key",
        "feature_name",
        "account_type",
        "category",
        "access_level",
        "trial_enabled",
        "trial_days",
        "description",
    )

    return Response(list(features))

from identity.permissions import get_current_account_type

from rest_framework.permissions import BasePermission, IsAuthenticated


class IsDeepafyAdmin(BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and (
                getattr(request.user, "is_superuser", False)
                or getattr(request.user, "is_staff", False)
            )
        )


@api_view(["PATCH"])
@permission_classes([IsDeepafyAdmin])
def update_feature_access(request, feature_key, account_type):
    if account_type not in {"personal", "professional", "company"}:
        return Response({"detail": "Invalid account_type."}, status=400)

    try:
        feature = FeatureAccessControl.objects.get(
            feature_key=feature_key,
            account_type=account_type,
        )
    except FeatureAccessControl.DoesNotExist:
        return Response({"detail": "Feature not found for this account type."}, status=404)

    allowed_fields = {
        "is_enabled",
        "access_level",
        "trial_enabled",
        "trial_days",
        "description",
    }

    for field in allowed_fields:
        if field in request.data:
            setattr(feature, field, request.data[field])

    feature.save()

    return Response({
        "feature_key": feature.feature_key,
        "feature_name": feature.feature_name,
        "account_type": feature.account_type,
        "category": feature.category,
        "is_enabled": feature.is_enabled,
        "access_level": feature.access_level,
        "trial_enabled": feature.trial_enabled,
        "trial_days": feature.trial_days,
        "description": feature.description,
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def start_feature_trial(request, feature_key):
    feature, current_account_type, error, error_status = get_current_feature(
        request,
        feature_key,
    )

    if error:
        return Response(
            {
                "detail": error,
                "feature_key": feature_key,
                "account_type": (
                    current_account_type.account_type
                    if current_account_type
                    else None
                ),
            },
            status=error_status or 400,
        )

    if feature.access_level != "premium":
        return Response({
            "access": "free",
            "feature_key": feature.feature_key,
            "account_type": feature.account_type,
        })

    if not feature.trial_enabled or feature.trial_days <= 0:
        return Response({
            "access": "premium",
            "trial_available": False,
            "feature_key": feature.feature_key,
            "account_type": feature.account_type,
        })

    return Response(
        start_feature_trial_for_user(request, feature)
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def check_feature_access(request, feature_key):
    access = get_feature_access(request, feature_key)

    if access["access"] == "error":
        return Response(
            {
                "detail": access["detail"],
                "feature_key": access["feature_key"],
                "account_type": access["account_type"],
            },
            status=access.get("status_code") or 400,
        )

    return Response(access)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def activate_premium(request):
    package_id = request.data.get("package_id")

    if not package_id:
        return Response({"detail": "package_id is required."}, status=400)

    try:
        package = PremiumPackage.objects.get(id=package_id, is_active=True)
    except PremiumPackage.DoesNotExist:
        return Response({"detail": "Premium package not found."}, status=404)

    now = timezone.now()
    current = UserPremiumSubscription.objects.filter(
        user=request.user,
        is_active=True,
        expires_at__gt=now,
        package__is_active=True,
    ).first()

    if current:
        return Response({
            "detail": "You already have an active Premium subscription.",
            "is_premium": True,
            "expires_at": current.expires_at,
        }, status=400)

    subscription = UserPremiumSubscription.objects.create(
        user=request.user,
        package=package,
        started_at=now,
        expires_at=now + timedelta(days=package.duration_days),
        is_active=True,
    )

    return Response({
        "success": True,
        "is_premium": True,
        "plan": package.name,
        "package_id": package.id,
        "duration_days": package.duration_days,
        "started_at": subscription.started_at,
        "expires_at": subscription.expires_at,
    }, status=201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_payment_transaction(request):
    from .models import PaymentMethod, PaymentTransaction

    package_id = request.data.get("package_id")
    payment_method_id = request.data.get("payment_method_id")
    payment_details = request.data.get("payment_details") or {}

    try:
        package = PremiumPackage.objects.get(id=package_id, is_active=True)
        payment_method = PaymentMethod.objects.get(id=payment_method_id, is_active=True)
    except (PremiumPackage.DoesNotExist, PaymentMethod.DoesNotExist):
        return Response({"detail": "Invalid package or payment method."}, status=400)

    if not isinstance(payment_details, dict):
        return Response({"detail": "Payment details must be an object."}, status=400)

    required_fields = payment_method.fields.filter(is_active=True, is_required=True, is_customer_input=True)
    missing_fields = [field.field_key for field in required_fields if not str(payment_details.get(field.field_key, "")).strip()]
    if missing_fields:
        return Response({"detail": "Required payment information is missing.", "missing_fields": missing_fields}, status=400)

    transaction = PaymentTransaction.objects.create(
        user=request.user,
        package=package,
        payment_method=payment_method,
        amount=package.price,
        currency=package.currency,
        transaction_id=f"DF-{timezone.now().strftime('%Y%m%d%H%M%S%f')}",
        payment_reference=str(payment_details.get("transaction_reference", "")).strip(),
        sender_account=str(payment_details.get("sender_account", "")).strip(),
        payment_details=payment_details,
        status="pending",
    )

    return Response({
        "success": True,
        "transaction_id": transaction.transaction_id,
        "status": transaction.status,
        "amount": transaction.amount,
        "currency": transaction.currency,
        "payment_method": payment_method.name,
    }, status=201)


@api_view(["POST"])
@authentication_classes([SessionAuthentication, JWTAuthentication])
@permission_classes([IsAuthenticated, IsDeepafyAdmin])
def review_payment_transaction(request, transaction_id):
    from .models import PaymentTransaction, UserPremiumSubscription

    action = str(request.data.get("action", "")).strip().lower()
    admin_note = str(request.data.get("admin_note", "")).strip()

    if action not in {"approve", "reject"}:
        return Response({"detail": "Action must be approve or reject."}, status=400)

    try:
        transaction = PaymentTransaction.objects.select_related("package", "payment_method", "user").get(id=transaction_id)
    except PaymentTransaction.DoesNotExist:
        return Response({"detail": "Payment transaction not found."}, status=404)

    if transaction.status != "pending":
        return Response({"detail": "Only pending transactions can be reviewed."}, status=400)

    now = timezone.now()

    if action == "reject":
        if not admin_note:
            return Response({"detail": "Rejection reason is required."}, status=400)
        transaction.status = "rejected"
        transaction.admin_note = admin_note
        transaction.verified_at = now
        transaction.save(update_fields=["status", "admin_note", "verified_at", "updated_at"])
        return Response({
            "success": True,
            "status": transaction.status,
            "transaction_id": transaction.transaction_id,
            "admin_note": transaction.admin_note,
        })

    current = UserPremiumSubscription.objects.filter(
        user=transaction.user,
        is_active=True,
        expires_at__gt=now,
        package__is_active=True,
    ).first()

    if current:
        return Response({"detail": "User already has an active Premium subscription."}, status=400)

    subscription = UserPremiumSubscription.objects.create(
        user=transaction.user,
        package=transaction.package,
        started_at=now,
        expires_at=now + timedelta(days=transaction.package.duration_days),
        is_active=True,
    )

    transaction.status = "approved"
    transaction.admin_note = admin_note
    transaction.verified_at = now
    transaction.save(update_fields=["status", "admin_note", "verified_at", "updated_at"])

    from notifications.services import create_notification
    create_notification(
        user=transaction.user,
        category="premium",
        notification_type="premium_payment_approved",
        title="Premium Payment Approved",
        message=f"Your payment for {transaction.package.name} has been approved. Your Premium subscription is now active.",
        source="payment",
        action_url="/dashboard",
        priority="normal",
    )

    return Response({
        "success": True,
        "status": transaction.status,
        "transaction_id": transaction.transaction_id,
        "plan": transaction.package.name,
        "subscription_id": subscription.id,
        "expires_at": subscription.expires_at,
    })


@api_view(["GET"])
@permission_classes([AllowAny])
def payment_methods(request):
    from .models import PaymentMethod
    methods = PaymentMethod.objects.filter(is_active=True).prefetch_related("fields")
    data = []
    for method in methods:
        data.append({
            "id": method.id,
            "name": method.name,
            "method_type": method.method_type,
            "verification_type": method.verification_type,
            "provider_key": method.provider_key,
            "logo_url": method.logo_url,
            "instructions": method.instructions,
            "display_order": method.display_order,
            "fields": [
                {
                    "field_key": field.field_key,
                    "field_label": field.field_label,
                    "field_type": field.field_type,
                    "placeholder": field.placeholder,
                    "help_text": field.help_text,
                    "is_required": field.is_required,
                    "is_active": field.is_active,
                    "is_customer_input": field.is_customer_input,
                    "value": field.value,
                    "display_order": field.display_order,
                }
                for field in method.fields.filter(is_active=True)
            ],
        })
    return Response(data)


@api_view(["GET"])
@permission_classes([AllowAny])
def premium_packages(request):
    packages = PremiumPackage.objects.filter(is_active=True).values(
        "id",
        "name",
        "duration_days",
        "price",
        "currency",
        "description",
    )

    return Response(list(packages))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def premium_status(request):
    now = timezone.now()

    subscription = (
        UserPremiumSubscription.objects
        .filter(
            user=request.user,
            is_active=True,
            expires_at__gt=now,
            package__is_active=True,
        )
        .select_related("package")
        .first()
    )

    if not subscription:
        return Response({
            "is_premium": False,
            "plan": "Free Personal Account",
            "expires_at": None,
        })

    return Response({
        "is_premium": True,
        "plan": subscription.package.name,
        "package_id": subscription.package.id,
        "duration_days": subscription.package.duration_days,
        "expires_at": subscription.expires_at,
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def editor_image_upload(request):
    uploaded_image = request.FILES.get("image")

    if not uploaded_image:
        return Response(
            {"detail": "image is required."},
            status=400,
        )

    try:
        from django.core.files.storage import default_storage
        from .services.media_service import process_editor_image

        processed_image = process_editor_image(uploaded_image)

        file_path = default_storage.save(
            f"editor/{processed_image.name}",
            processed_image,
        )

        image_url = request.build_absolute_uri(
            default_storage.url(file_path)
        )

        return Response({
            "success": True,
            "url": image_url,
            "path": file_path,
        })

    except ValueError as error:
        return Response(
            {"detail": str(error)},
            status=400,
        )


# ---------------------------------------------------------------------------
# Messaging Appearance API
# ---------------------------------------------------------------------------

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def messaging_appearance(request):
    color_access = get_feature_access(request, "messaging_background_color")
    image_access = get_feature_access(request, "messaging_background_image")

    if color_access["access"] == "error":
        return Response({"detail": color_access["detail"]}, status=400)

    if image_access["access"] == "error":
        return Response({"detail": image_access["detail"]}, status=400)

    account_type = color_access["account_type"]

    appearance, _ = MessagingAppearance.objects.get_or_create(
        identity=request.user,
        account_type=account_type,
    )

    return Response({
        "success": True,
        "account_type": account_type,
        "background_color": appearance.background_color,
        "background_opacity": appearance.background_opacity,
        "background_image": (
            request.build_absolute_uri(appearance.background_image.url)
            if appearance.background_image
            else ""
        ),
        "background_visual_priority": appearance.background_visual_priority,
        "tab_color_enabled": appearance.tab_color_enabled,
        "tab_color": appearance.tab_color,
        "messaging_font_family": appearance.messaging_font_family,
        "features": {
            "background_color": color_access,
            "background_image": image_access,
        },
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def messaging_appearance_update(request):
    color_access = get_feature_access(request, "messaging_background_color")

    if color_access["access"] == "error":
        return Response({"detail": color_access["detail"]}, status=400)

    if color_access["access"] == "locked":
        return Response({"detail": "Background Color access is locked."}, status=403)

    background_color = request.data.get("background_color")
    background_visual_priority = request.data.get("background_visual_priority", "color")
    tab_color_enabled = request.data.get("tab_color_enabled")
    tab_color = request.data.get("tab_color")
    messaging_font_family = request.data.get("messaging_font_family")

    background_opacity = request.data.get("background_opacity")

    if background_opacity is not None:
        try:
            background_opacity = int(background_opacity)
        except (TypeError, ValueError):
            return Response({"detail": "Invalid background_opacity."}, status=400)

        if not 0 <= background_opacity <= 100:
            return Response({"detail": "background_opacity must be between 0 and 100."}, status=400)


    if not background_color:
        return Response({"detail": "background_color is required."}, status=400)

    if background_visual_priority not in ["color", "image"]:
        return Response({"detail": "Invalid background_visual_priority."}, status=400)

    appearance, _ = MessagingAppearance.objects.get_or_create(
        identity=request.user,
        account_type=color_access["account_type"],
    )

    appearance.background_color = background_color
    appearance.background_visual_priority = background_visual_priority

    if tab_color_enabled is not None:
        appearance.tab_color_enabled = str(tab_color_enabled).lower() == "true"

    if tab_color:
        appearance.tab_color = tab_color

    if messaging_font_family:
        appearance.messaging_font_family = messaging_font_family

    if background_opacity is not None:
        appearance.background_opacity = background_opacity

    appearance.save(update_fields=[
        "background_color",
        "background_visual_priority",
        "tab_color_enabled",
        "tab_color",
        "messaging_font_family",
        "background_opacity",
        "updated_at",
    ])

    return Response({
        "success": True,
        "account_type": color_access["account_type"],
        "background_color": appearance.background_color,
        "tab_color_enabled": appearance.tab_color_enabled,
        "tab_color": appearance.tab_color,
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def messaging_appearance_image_update(request):
    image_access = get_feature_access(request, "messaging_background_image")

    if image_access["access"] == "error":
        return Response({"detail": image_access["detail"]}, status=400)

    if image_access["access"] == "locked":
        return Response({"detail": "Background Image access is locked."}, status=403)

    if "background_image" not in request.FILES:
        return Response({"detail": "background_image is required."}, status=400)

    try:
        processed_image = process_image(
            request.FILES["background_image"],
            preset="background",
        )
    except ValueError as error:
        return Response({"detail": str(error)}, status=400)

    appearance, _ = MessagingAppearance.objects.get_or_create(
        identity=request.user,
        account_type=image_access["account_type"],
    )

    old_image = appearance.background_image.name if appearance.background_image else None

    appearance.background_image = processed_image
    appearance.background_visual_priority = "image"
    appearance.save(update_fields=["background_image", "background_visual_priority", "updated_at"])

    if old_image:
        appearance.background_image.storage.delete(old_image)

    return Response({
        "success": True,
        "account_type": image_access["account_type"],
        "background_image": (
            request.build_absolute_uri(appearance.background_image.url)
            if appearance.background_image
            else ""
        ),
        "background_visual_priority": appearance.background_visual_priority,
    })


# ---------------------------------------------------------------------------
# Central Popup API
# ---------------------------------------------------------------------------

from datetime import datetime

from django.utils import timezone

from .models import CentralPopupSetting, CentralPopupRegistry


def _popup_schedule_is_active(setting, now):
    if not setting.schedule_enabled:
        return True

    current_date = now.date()
    current_time = now.time()

    if setting.repeat_yearly:
        if setting.start_date and current_date.month < setting.start_date.month:
            return False

        if (
            setting.start_date
            and current_date.month == setting.start_date.month
            and current_date.day < setting.start_date.day
        ):
            return False

        if setting.end_date and current_date.month > setting.end_date.month:
            return False

        if (
            setting.end_date
            and current_date.month == setting.end_date.month
            and current_date.day > setting.end_date.day
        ):
            return False
    else:
        if setting.start_date and current_date < setting.start_date:
            return False

        if setting.end_date and current_date > setting.end_date:
            return False

    if setting.display_start_time and current_time < setting.display_start_time:
        return False

    if setting.display_end_time and current_time > setting.display_end_time:
        return False

    return True


def _central_popup_box_shadow_css(setting):
    shadows = setting.box_shadows or []

    if not isinstance(shadows, list) or not shadows:
        return setting.box_shadow or ""

    css_shadows = []

    for shadow in shadows[:5]:
        if not isinstance(shadow, dict):
            continue

        color = str(shadow.get("color", "#000000")).strip()

        if color.startswith("#"):
            hex_color = color[1:]
            if len(hex_color) == 3:
                hex_color = "".join(char * 2 for char in hex_color)
            if len(hex_color) != 6:
                continue
            try:
                red = int(hex_color[0:2], 16)
                green = int(hex_color[2:4], 16)
                blue = int(hex_color[4:6], 16)
            except ValueError:
                continue
        else:
            continue

        try:
            opacity = max(0, min(100, float(shadow.get("opacity", 25)))) / 100
            x_offset = float(shadow.get("x", 0))
            y_offset = float(shadow.get("y", 8))
            blur = max(0, float(shadow.get("blur", 20)))
            spread = float(shadow.get("spread", 0))
        except (TypeError, ValueError):
            continue

        inset = bool(shadow.get("inset"))

        if not inset and blur > 0:
            edge_opacity = opacity * 0.20
            css_shadows.append(
                f"{x_offset:g}px {y_offset:g}px 0px {spread:g}px "
                f"rgba({red}, {green}, {blue}, {edge_opacity:g})"
            )

        inset_prefix = "inset " if inset else ""
        css_shadows.append(
            f"{inset_prefix}{x_offset:g}px {y_offset:g}px "
            f"{blur:g}px {spread:g}px "
            f"rgba({red}, {green}, {blue}, {opacity:g})"
        )

    return ", ".join(css_shadows) if css_shadows else (setting.box_shadow or "")


def _serialize_popup_setting(setting, popup):
    background_image = ""

    if setting.background_image:
        background_image = setting.background_image.url

    return {
        "popup_id": popup.popup_id,
        "popup_name": popup.popup_name,
        "popup_type": popup.popup_type,

        "enabled": setting.is_enabled,

        "content": {
            "title": setting.content_title,
            "subtitle": setting.content_subtitle,
            "body": setting.content_body,
            "button_url": setting.button_url,
        },

        "layout": {
            "size": setting.size,
            "position": setting.position,
            "width": setting.width,
            "height": setting.height,
        },

        "background": {
            "color": setting.background_color,
            "opacity": setting.background_opacity,
            "image": background_image,
            "visual_priority": setting.background_visual_priority,
        },

        "border": {
            "value": setting.border,
            "radius": setting.border_radius,
            "shadow": _central_popup_box_shadow_css(setting),
        },

        "backdrop": {
            "enabled": setting.backdrop_enabled,
            "color": setting.backdrop_color,
            "opacity": setting.backdrop_opacity,
            "blur": setting.backdrop_blur,
        },

        "close_behavior": {
            "show_close_button": setting.show_close_button,
            "close_on_outside_click": setting.close_on_outside_click,
            "close_on_escape": setting.close_on_escape,
            "auto_close_enabled": setting.auto_close_enabled,
            "auto_close_seconds": setting.auto_close_seconds,
        },

        "typography": {
            "font_family": setting.font_family,
            "title_font_size": setting.title_font_size,
            "title_font_weight": setting.title_font_weight,
            "title_color": setting.title_color,
            "body_font_size": setting.body_font_size,
            "body_font_weight": setting.body_font_weight,
            "body_color": setting.body_color,
            "body_secondary_color": setting.body_secondary_color,
            "body_link_color": setting.body_link_color,
            "line_height": setting.line_height,
            "letter_spacing": setting.letter_spacing,
            "text_align": setting.text_align,
        },

        "header": {
            "enabled": setting.header_enabled,
            "title": setting.header_title,
            "subtitle": setting.header_subtitle,
            "alignment": setting.header_alignment,
            "height": setting.header_height,
            "border": setting.header_border,
            "background_color": setting.header_background_color,
            "title_color": setting.header_title_color,
            "subtitle_color": setting.header_subtitle_color,
            "title_typography": {
                "font_family": setting.header_title_font_family,
                "font_size": setting.header_title_font_size,
                "font_weight": setting.header_title_font_weight,
                "line_height": setting.header_title_line_height,
                "letter_spacing": setting.header_title_letter_spacing,
            },
            "subtitle_typography": {
                "font_family": setting.header_subtitle_font_family,
                "font_size": setting.header_subtitle_font_size,
                "font_weight": setting.header_subtitle_font_weight,
                "line_height": setting.header_subtitle_line_height,
                "letter_spacing": setting.header_subtitle_letter_spacing,
            },
        },

        "button": {
            "enabled": setting.button_enabled,
            "text": setting.button_text,
            "background_color": setting.button_background_color,
            "text_color": setting.button_text_color,
            "font_size": setting.button_font_size,
            "font_weight": setting.button_font_weight,
            "border": setting.button_border,
            "border_radius": setting.button_border_radius,
            "padding": setting.button_padding,
            "alignment": setting.button_alignment,
        },

        "tabs": {
            "background_color": setting.tab_background_color,
            "active_background_color": setting.tab_active_background_color,
            "text_color": setting.tab_text_color,
            "active_text_color": setting.tab_active_text_color,
            "border_color": setting.tab_border_color,
            "font_family": setting.tab_font_family,
            "font_size": setting.tab_font_size,
            "font_weight": setting.tab_font_weight,
            "active_font_weight": setting.tab_active_font_weight,
        },

        "animation": {
            "type": setting.animation,
            "duration": setting.animation_duration,
        },

        "mobile": {
            "enabled": setting.mobile_enabled,
            "width": setting.mobile_width,
            "height": setting.mobile_height,
            "position": setting.mobile_position,
            "bottom_sheet": setting.mobile_bottom_sheet,
            "border_radius": setting.mobile_border_radius,
            "padding": setting.mobile_padding,
        },
    }


@api_view(["GET"])
@permission_classes([AllowAny])
def central_popup_settings(request):
    """
    Return active Central Popup settings for the requested country.

    Query parameters:
        country_id   -> Country primary key
        country_code -> Country code
        popup_id     -> Optional technical Popup ID

    If popup_id is omitted, all matching active popup configurations
    are returned.
    """

    country_id = request.query_params.get("country_id")
    country_code = request.query_params.get("country_code")
    popup_id = request.query_params.get("popup_id")

    if not country_id and not country_code:
        return Response(
            {
                "success": False,
                "detail": "country_id or country_code is required.",
            },
            status=400,
        )

    settings = (
        CentralPopupSetting.objects
        .filter(is_enabled=True)
        .prefetch_related("popups")
        .select_related("country")
    )

    if country_id:
        settings = settings.filter(country_id=country_id)
    else:
        settings = settings.filter(country__code__iexact=country_code)

    now = timezone.localtime()

    # Newest updated setting has priority for each country + popup.
    settings = settings.order_by("-updated_at", "-id")

    latest_settings_by_popup = {}

    for setting in settings:
        if not _popup_schedule_is_active(setting, now):
            continue

        active_popups = [
            popup
            for popup in setting.popups.all()
            if popup.is_active
        ]

        if setting.all_popups:
            active_popups = list(
                CentralPopupRegistry.objects.filter(is_active=True)
            )

        if popup_id:
            active_popups = [
                popup
                for popup in active_popups
                if popup.popup_id == popup_id
            ]

        for popup in active_popups:
            if popup.popup_id not in latest_settings_by_popup:
                latest_settings_by_popup[popup.popup_id] = (
                    setting,
                    popup,
                )

    results = [
        _serialize_popup_setting(setting, popup)
        for setting, popup in latest_settings_by_popup.values()
    ]

    return Response(
        {
            "success": True,
            "country": (
                {
                    "id": settings[0].country_id,
                    "name": settings[0].country.name,
                    "code": settings[0].country.code,
                }
                if settings
                else None
            ),
            "popup_count": len(results),
            "popups": results,
        }
    )



def _resolve_gallery_recipient(receiver, sender_account, requested_type):
    from identity.models import AccountType

    if requested_type is not None:
        if not isinstance(requested_type, str):
            return None, "Invalid receiver account type."

        account_type = requested_type.strip().lower()
    else:
        account_type, error = _resolve_dmail_mailbox_account_type(
            receiver,
            sender_account.account_type,
        )

        if error:
            return None, error

    account = AccountType.objects.filter(
        identity=receiver,
        account_type=account_type,
        is_active=True,
    ).first()

    if account is None:
        return None, "Receiver account is unavailable."

    return account, None


def _save_message_gallery_attachments(
    sender_account,
    recipient_account,
    photo_ids,
    **channel,
):
    from django.core.exceptions import PermissionDenied
    from core.services.gallery_attachment import create_gallery_attachments

    try:
        create_gallery_attachments(
            sender_account=sender_account,
            recipient_account=recipient_account,
            photo_ids=photo_ids,
            **channel,
        )
    except ValidationError as exc:
        transaction.set_rollback(True)
        return Response(
            {"success": False, "detail": "; ".join(exc.messages)},
            status=400,
        )
    except PermissionDenied as exc:
        transaction.set_rollback(True)
        return Response(
            {"success": False, "detail": str(exc)},
            status=403,
        )

    return None




@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def messaging_attachment_file(request, attachment_id):
    from django.core.exceptions import PermissionDenied
    from django.http import FileResponse, Http404
    from core.services.gallery_attachment import get_attachment_photo

    viewer, error = resolve_active_workspace(request)

    if error:
        return error

    try:
        photo = get_attachment_photo(
            attachment_id,
            viewer,
        )

        response = FileResponse(
            photo.file.open("rb")
        )

    except PermissionDenied:
        raise Http404

    except (FileNotFoundError, OSError):
        raise Http404

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"

    return response

@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def message_send(request):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    raw_receivers = request.data.get("receivers")

    if raw_receivers is None:
        raw_receivers = [
            item.strip()
            for item in str(request.data.get("receiver", "")).split(",")
            if item.strip()
        ]

    if not isinstance(raw_receivers, list):
        return Response(
            {"success": False, "detail": "Invalid recipient list."},
            status=400,
        )

    if any(not isinstance(item, str) for item in raw_receivers):
        return Response(
            {"success": False, "detail": "Invalid recipient."},
            status=400,
        )

    receivers = [item.strip() for item in raw_receivers if item.strip()]

    if len({item.lower() for item in receivers}) != len(receivers):
        return Response(
            {"success": False, "detail": "Duplicate recipients are not allowed."},
            status=400,
        )

    receiver_value = receivers[0] if receivers else ""
    body = str(request.data.get("body", "")).strip()

    photo_ids = request.data.get("gallery_photo_ids", [])

    if not isinstance(photo_ids, list):
        return Response(
            {"success": False, "detail": "Invalid photo list."},
            status=400,
        )

    if not receiver_value:
        return Response(
            {
                "success": False,
                "detail": "Receiver is required.",
            },
            status=400,
        )

    if not body and not photo_ids:
        return Response(
            {
                "success": False,
                "detail": "Message or gallery photo is required.",
            },
            status=400,
        )

    from django.db import transaction

    if len(receivers) > 1 and request.data.get("facility_share") is not None:
        return Response(
            {"success": False, "detail": "Facility sharing supports one recipient."},
            status=400,
        )

    responses = []

    with transaction.atomic():
        for receiver_value in receivers:
            result = _message_send_single(
                request, identity, receiver_value, body, photo_ids
            )

            if result.status_code >= 400:
                transaction.set_rollback(True)
                return result

            responses.append(result.data["message"])

    return Response(
        {
            "success": True,
            "message": responses[0],
            "messages": responses,
        },
        status=201,
    )


def _message_send_single(
    request, identity, receiver_value, body, photo_ids
):
    from django.db.models import Q
    from identity.models import UserIdentity

    receiver = (
        UserIdentity.objects
        .filter(
            Q(username__iexact=receiver_value)
            | Q(email__iexact=receiver_value)
        )
        .first()
    )

    if receiver is None:
        return Response(
            {
                "success": False,
                "detail": "Receiver not found.",
            },
            status=404,
        )

    if receiver.pk == identity.pk:
        return Response(
            {
                "success": False,
                "detail": "You cannot send a message to yourself.",
            },
            status=400,
        )


    if photo_ids:
        sender_account, workspace_error = resolve_active_workspace(request)

        if workspace_error:
            return workspace_error

        receiver_account, error = _resolve_gallery_recipient(
            receiver,
            sender_account,
            request.data.get("receiver_account_type"),
        )

        if error:
            return Response(
                {"success": False, "detail": error},
                status=400,
            )

    facility_share_data = request.data.get("facility_share")
    shared_facility = None

    if facility_share_data is not None:
        if not isinstance(facility_share_data, dict):
            return Response(
                {"success": False, "detail": "Invalid facility share data."},
                status=400,
            )

        try:
            share_department_id = int(facility_share_data.get("department_id"))
            share_facility_id = int(facility_share_data.get("facility_id"))
        except (TypeError, ValueError):
            return Response(
                {"success": False, "detail": "Invalid facility share identifiers."},
                status=400,
            )

        from institution.models import InstitutionDepartmentFacility

        shared_facility = InstitutionDepartmentFacility.objects.filter(
            id=share_facility_id,
            department_id=share_department_id,
        ).first()

        if shared_facility is None:
            return Response(
                {"success": False, "detail": "Facility not found."},
                status=404,
            )

    from django.db import transaction

    with transaction.atomic():
        conversation = (
            MessageConversation.objects
            .filter(
                Q(participant_one=identity, participant_two=receiver)
                | Q(participant_one=receiver, participant_two=identity)
            )
            .first()
        )

        if conversation is None:
            first, second = (
                (identity, receiver)
                if identity.pk < receiver.pk
                else (receiver, identity)
            )

            conversation = MessageConversation.objects.create(
                participant_one=first,
                participant_two=second,
            )

        message = Message.objects.create(
            conversation=conversation,
            sender=identity,
            receiver=receiver,
            body=body,
        )


        if photo_ids:
            attachment_error = _save_message_gallery_attachments(
                sender_account,
                receiver_account,
                photo_ids,
                message=message,
            )

            if attachment_error:
                return attachment_error

        conversation.save(update_fields=["updated_at"])

        if shared_facility is not None:
            from institution.models import InstitutionDepartmentFacilityShare

            InstitutionDepartmentFacilityShare.objects.create(
                facility=shared_facility,
                identity=identity,
            )

    return Response(
        {
            "success": True,
            "message": {
                "id": message.id,
                "conversation_id": conversation.id,
                "sender_id": str(identity.user_id),
                "sender_username": identity.username,
                "receiver_id": str(receiver.user_id),
                "receiver_username": receiver.username,
                "body": message.body,
                "is_read": message.is_read,
                "created_at": message.created_at,
            },
        },
        status=201,
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def message_conversation_detail(request, conversation_id):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    conversation = (
        MessageConversation.objects
        .select_related("participant_one", "participant_two")
        .filter(id=conversation_id)
        .first()
    )

    if conversation is None:
        return Response(
            {
                "success": False,
                "detail": "Conversation not found.",
            },
            status=404,
        )

    if identity.pk not in {
        conversation.participant_one_id,
        conversation.participant_two_id,
    }:
        return Response(
            {
                "success": False,
                "detail": "You are not a participant in this conversation.",
            },
            status=403,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    messages = (
        Message.objects
        .select_related("sender", "receiver")
        .prefetch_related(_gallery_attachment_prefetch(account_type))
        .filter(conversation=conversation)
        .order_by("created_at", "id")
    )

    return Response(
        {
            "success": True,
            "conversation": {
                "id": conversation.id,
                "participant_one_id": str(conversation.participant_one.user_id),
                "participant_one_username": conversation.participant_one.username,
                "participant_two_id": str(conversation.participant_two.user_id),
                "participant_two_username": conversation.participant_two.username,
            },
            "messages": [
                {
                    "id": message.id,
                    "sender_id": str(message.sender.user_id),
                    "sender_username": message.sender.username,
                    "receiver_id": str(message.receiver.user_id),
                    "receiver_username": message.receiver.username,
                    "body": message.body,
                    "gallery_attachments": _serialize_gallery_attachments(message),
                    "is_read": message.is_read,
                    "created_at": message.created_at,
                }
                for message in messages
            ],
        }
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def message_conversations(request):
    from django.db.models import Q

    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    conversations = (
        MessageConversation.objects
        .filter(
            Q(participant_one=identity)
            | Q(participant_two=identity)
        )
        .prefetch_related("messages")
        .order_by("-updated_at")
    )

    return Response(
        {
            "success": True,
            "conversations": [
                {
                    "id": conversation.id,
                    "participant_one_id": str(conversation.participant_one.user_id),
                    "participant_one_identity_id": conversation.participant_one.id,
                    "participant_one_username": conversation.participant_one.username,
                    "participant_two_id": str(conversation.participant_two.user_id),
                    "participant_two_identity_id": conversation.participant_two.id,
                    "participant_two_username": conversation.participant_two.username,
                    "updated_at": conversation.updated_at,
                }
                for conversation in conversations
            ],
        }
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_mailbox_move(request, message_id):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )

    folder = request.data.get("folder")

    if folder not in {"inbox", "sent", "archived", "trash"}:
        return Response(
            {
                "success": False,
                "detail": "Invalid mailbox folder.",
            },
            status=400,
        )

    mailbox = (
        DmailMailbox.objects
        .filter(
            dmail_id=message_id,
            user=identity,
            account_type=account_type.account_type,
        )
        .first()
    )

    if mailbox is None:
        return Response(
            {
                "success": False,
                "detail": "Dmail not found.",
            },
            status=404,
        )

    mailbox.folder = folder
    mailbox.save(update_fields=["folder", "updated_at"])

    return Response(
        {
            "success": True,
            "message_id": message_id,
            "folder": folder,
        },
        status=200,
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_inbox(request):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {"success": False, "detail": "Authentication credentials were not provided."},
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {"success": False, "detail": "Active account type not found."},
            status=400,
        )

    mailboxes = (
        DmailMailbox.objects
        .filter(
            user=identity,
            folder="inbox",
            account_type=account_type.account_type,
        )
        .select_related(
            "dmail",
            "dmail__sender",
            "dmail__receiver",
        )
        .prefetch_related(_dmail_mailbox_gallery_attachment_prefetch(account_type))
        .order_by("-dmail__created_at")
    )

    results = []

    for mailbox in mailboxes:
        dmail = mailbox.dmail
        sender = dmail.sender

        results.append(
            {
                "id": dmail.id,
                "sender_id": str(sender.user_id),
                "sender_name": (
                    f"{sender.first_name} {sender.last_name}"
                ).strip() or sender.username or sender.email,
                "sender_username": sender.username,
                "subject": dmail.subject,
                "body": dmail.body,
                "gallery_attachments": _serialize_gallery_attachments(dmail),
                "file_attachments": _serialize_dmail_files(dmail),
                "is_read": mailbox.is_read,
                "is_starred": mailbox.is_starred,
                "is_important": mailbox.is_important,
                "created_at": dmail.created_at,
            }
        )

    return Response(
        {
            "success": True,
            "folder": "inbox",
            "account_type": account_type.account_type,
            "count": len(results),
            "messages": results,
        }
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_mailbox_list(request):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {"success": False, "detail": "Authentication credentials were not provided."},
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {"success": False, "detail": "Active account type not found."},
            status=400,
        )

    folder = request.query_params.get("folder")

    if folder not in {"archived", "trash"}:
        return Response(
            {"success": False, "detail": "Invalid mailbox folder."},
            status=400,
        )

    mailboxes = (
        DmailMailbox.objects
        .filter(
            user=identity,
            folder=folder,
            account_type=account_type.account_type,
        )
        .select_related(
            "dmail",
            "dmail__sender",
            "dmail__receiver",
        )
        .order_by("-dmail__created_at")
    )

    results = []

    for mailbox in mailboxes:
        dmail = mailbox.dmail
        sender = dmail.sender
        receiver = dmail.receiver

        results.append(
            {
                "id": dmail.id,
                "sender_id": str(sender.user_id),
                "sender_name": (
                    f"{sender.first_name} {sender.last_name}"
                ).strip() or sender.username or sender.email,
                "sender_username": sender.username,
                "receiver_id": str(receiver.user_id) if receiver else None,
                "receiver_name": (
                    f"{receiver.first_name} {receiver.last_name}"
                ).strip() if receiver else None,
                "receiver_username": receiver.username if receiver else None,
                "subject": dmail.subject,
                "body": dmail.body,
                "is_read": mailbox.is_read,
                "is_starred": mailbox.is_starred,
                "is_important": mailbox.is_important,
                "created_at": dmail.created_at,
            }
        )

    return Response(
        {
            "success": True,
            "folder": folder,
            "account_type": account_type.account_type,
            "count": len(results),
            "messages": results,
        }
    )



@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_recipient_search(request):
    from django.db.models import Q

    identity = get_authenticated_identity(request)
    account, error = resolve_active_workspace(request)

    if error:
        return error

    if account is None:
        return Response({"results": []})

    query = request.query_params.get("q", "").strip().lstrip("@")

    if not query:
        return Response({"results": []})

    identity_model = identity.__class__

    candidates = identity_model.objects.filter(
        username__icontains=query,
        is_active=True,
    ).exclude(pk=identity.pk).order_by("username", "pk")

    sent = Dmail.objects.filter(
        sender=identity,
        account_type=account.account_type,
    ).order_by("-created_at", "-pk")

    recent_ids = []
    seen = set()

    for mail in sent:
        ids = list(mail.recipients.values_list(
            "recipient_account__identity_id", flat=True
        ))

        if mail.receiver_id:
            ids.append(mail.receiver_id)

        for recipient_id in ids:
            if recipient_id not in seen:
                seen.add(recipient_id)
                recent_ids.append(recipient_id)

    candidate_map = {item.pk: item for item in candidates}

    ordered = [
        candidate_map[pk]
        for pk in recent_ids
        if pk in candidate_map
    ]

    ordered.extend(
        item for item in candidates
        if item.pk not in seen
    )

    return Response({
        "results": [
            {
                "id": item.pk,
                "user_id": str(item.user_id),
                "username": item.username,
                "first_name": item.first_name,
                "last_name": item.last_name,
                "previously_sent": item.pk in seen,
            }
            for item in ordered[:20]
        ]
    })


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
@transaction.atomic
def dmail_send(request):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )


    from django.db.models import Q
    from core.models import DmailRecipient

    subject = str(request.data.get("subject", "")).strip()
    body = str(request.data.get("body", "")).strip()
    photo_ids = request.data.get("gallery_photo_ids", [])
    if isinstance(photo_ids, str):
        import json
        try:
            photo_ids = json.loads(photo_ids)
        except (ValueError, TypeError):
            return Response({"detail": "Invalid gallery list."}, status=400)

    uploaded_files, file_error = _validate_dmail_files(request)
    if file_error:
        return Response({"detail": file_error}, status=400)

    def recipient_values(value):
        if isinstance(value, str):
            return [
                item.strip()
                for item in value.split(",")
                if item.strip()
            ]
        if isinstance(value, list):
            return [
                item.strip()
                for item in value
                if isinstance(item, str) and item.strip()
            ]
        return None

    to_values = recipient_values(
        request.data.get("to", request.data.get("receiver", ""))
    )
    cc_values = recipient_values(request.data.get("cc", []))
    bcc_values = recipient_values(request.data.get("bcc", []))

    if (
        to_values is None
        or cc_values is None
        or bcc_values is None
        or not isinstance(photo_ids, list)
    ):
        return Response(
            {"success": False, "detail": "Invalid recipient or photo list."},
            status=400,
        )

    if not to_values:
        return Response(
            {"success": False, "detail": "Receiver is required."},
            status=400,
        )

    if not subject and not body and not photo_ids and not uploaded_files:
        return Response(
            {"success": False, "detail": "Message or attachment is required."},
            status=400,
        )

    recipients = []
    seen_accounts = set()

    recipient_groups = [
        (DmailRecipient.RecipientType.TO, to_values),
        (DmailRecipient.RecipientType.CC, cc_values),
        (DmailRecipient.RecipientType.BCC, bcc_values),
    ]

    for recipient_type, values in recipient_groups:
        for value in values:
            receiver = identity.__class__.objects.filter(
                Q(username__iexact=value)
                | Q(email__iexact=value)
            ).first()

            if receiver is None:
                return Response(
                    {
                        "success": False,
                        "detail": f"Recipient not found: {value}",
                    },
                    status=404,
                )

            if receiver.pk == identity.pk:
                return Response(
                    {
                        "success": False,
                        "detail": "You cannot send a Dmail to yourself.",
                    },
                    status=400,
                )

            explicit_account = (
                request.data.get("receiver_account_type")
                if recipient_type == DmailRecipient.RecipientType.TO
                else None
            )

            receiver_account, error = _resolve_gallery_recipient(
                receiver,
                account_type,
                explicit_account,
            )

            if error:
                return Response(
                    {"success": False, "detail": error},
                    status=400,
                )

            if receiver_account.pk in seen_accounts:
                continue

            seen_accounts.add(receiver_account.pk)

            recipients.append({
                "identity": receiver,
                "account": receiver_account,
                "type": recipient_type,
            })

    primary = next(
        (
            item for item in recipients
            if item["type"] == DmailRecipient.RecipientType.TO
        ),
        None,
    )

    if primary is None:
        return Response(
            {"success": False, "detail": "Primary receiver is required."},
            status=400,
        )

    dmail = Dmail.objects.create(
        sender=identity,
        receiver=primary["identity"],
        account_type=account_type.account_type,
        subject=subject,
        body=body,
        thread_id=uuid.uuid4(),
    )

    DmailRecipient.objects.bulk_create([
        DmailRecipient(
            dmail=dmail,
            recipient_account=item["account"],
            recipient_type=item["type"],
        )
        for item in recipients
    ])

    if photo_ids:
        attachment_error = _save_message_gallery_attachments(
            account_type,
            primary["account"],
            photo_ids,
            dmail=dmail,
        )

        if attachment_error:
            return attachment_error

    DmailMailbox.objects.create(
        dmail=dmail,
        user=identity,
        account_type=account_type.account_type,
        folder="sent",
        is_read=True,
    )

    sender_name = (
        f"{identity.first_name} {identity.last_name}"
    ).strip() or identity.username or identity.email

    _save_dmail_files(dmail, uploaded_files)

    notification_message = f"{sender_name} sent you a new Dmail."

    if subject:
        notification_message += f" Subject: {subject}"

    for item in recipients:
        DmailMailbox.objects.create(
            dmail=dmail,
            user=item["identity"],
            account_type=item["account"].account_type,
            folder="inbox",
            is_read=False,
        )

        create_notification(
            user=item["identity"],
            category="message",
            notification_type="new_dmail",
            title="New Dmail",
            message=notification_message,
            source="dmail",
            action_url="/messages",
            priority="normal",
        )

    return Response(
        {
            "success": True,
            "message": "Dmail sent successfully.",
            "dmail": {
                "id": dmail.id,
                "receiver_id": str(primary["identity"].user_id),
                "receiver_username": primary["identity"].username,
                "receiver_email": primary["identity"].email,
                "subject": dmail.subject,
                "created_at": dmail.created_at,
                "recipient_count": len(recipients),
            },
        },
        status=201,
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_reply(request, message_id):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )

    has_access = DmailMailbox.objects.filter(
        dmail_id=message_id,
        user=identity,
        account_type=account_type.account_type,
    ).exists()

    parent = (
        Dmail.objects
        .select_related("sender", "receiver")
        .filter(id=message_id)
        .first()
        if has_access else None
    )

    if parent is None:
        return Response(
            {
                "success": False,
                "detail": "Message not found.",
            },
            status=404,
        )

    body = str(request.data.get("body", "")).strip()
    subject = str(request.data.get("subject", "")).strip()

    if not body and not subject:
        return Response(
            {
                "success": False,
                "detail": "Subject or body is required.",
            },
            status=400,
        )


    from core.models import DmailRecipient
    from identity.models import AccountType

    reply_all = request.data.get("reply_all", False)

    if not isinstance(reply_all, bool):
        return Response(
            {"success": False, "detail": "Invalid reply_all value."},
            status=400,
        )

    original_recipients = list(
        parent.recipients.select_related(
            "recipient_account__identity"
        )
    )

    original_sender = AccountType.objects.filter(
        identity=parent.sender,
        account_type=parent.account_type,
        is_active=True,
    ).first()

    candidates = []

    if original_sender and original_sender.pk != account_type.pk:
        candidates.append(original_sender)
    else:
        candidates.extend(
            item.recipient_account
            for item in original_recipients
            if item.recipient_type == "to"
            and item.recipient_account.pk != account_type.pk
        )

    is_bcc = any(
        item.recipient_type == "bcc"
        and item.recipient_account.pk == account_type.pk
        for item in original_recipients
    )

    if reply_all and not is_bcc:
        candidates.extend(
            item.recipient_account
            for item in original_recipients
            if item.recipient_type in ("to", "cc")
            and item.recipient_account.pk != account_type.pk
        )

    reply_accounts = []
    seen = set()

    for candidate in candidates:
        if candidate.is_active and candidate.pk not in seen:
            seen.add(candidate.pk)
            reply_accounts.append(candidate)

    if not reply_accounts:
        return Response(
            {"success": False, "detail": "Reply receiver not found."},
            status=400,
        )

    primary_account = reply_accounts[0]
    receiver = primary_account.identity
    receiver_account_type = primary_account.account_type

    thread_id = parent.thread_id or uuid.uuid4()

    dmail = Dmail.objects.create(
        sender=identity,
        receiver=receiver,
        account_type=account_type.account_type,
        subject=subject or parent.subject,
        body=body,
        thread_id=thread_id,
        parent=parent,
    )


    DmailRecipient.objects.bulk_create([
        DmailRecipient(
            dmail=dmail,
            recipient_account=recipient,
            recipient_type="to" if index == 0 else "cc",
        )
        for index, recipient in enumerate(reply_accounts)
    ])

    if parent.thread_id is None:
        parent.thread_id = thread_id
        parent.save(update_fields=["thread_id", "updated_at"])


    DmailMailbox.objects.create(
        dmail=dmail,
        user=identity,
        account_type=account_type.account_type,
        folder="sent",
        is_read=True,
    )

    sender_name = (
        f"{identity.first_name} {identity.last_name}"
    ).strip() or identity.username or identity.email

    notification_message = f"{sender_name} replied to your Dmail."

    if dmail.subject:
        notification_message += f" Subject: {dmail.subject}"

    for recipient in reply_accounts:
        DmailMailbox.objects.create(
            dmail=dmail,
            user=recipient.identity,
            account_type=recipient.account_type,
            folder="inbox",
            is_read=False,
        )

        create_notification(
            user=recipient.identity,
            category="message",
            notification_type="new_dmail",
            title="Dmail Reply",
            message=notification_message,
            source="dmail",
            action_url="/messages",
            priority="normal",
        )

    return Response(
        {
            "success": True,
            "message": "Dmail reply sent successfully.",
            "dmail": {
                "id": dmail.id,
                "parent_id": parent.id,
                "thread_id": str(thread_id),
                "receiver_id": str(receiver.user_id),
                "receiver_username": receiver.username,
                "subject": dmail.subject,
                "body": dmail.body,
                "created_at": dmail.created_at,
            },
        },
        status=201,
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_thread(request, message_id):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )

    has_access = DmailMailbox.objects.filter(
        dmail_id=message_id,
        user=identity,
        account_type=account_type.account_type,
    ).exists()

    message = (
        Dmail.objects
        .select_related("sender", "receiver")
        .filter(id=message_id)
        .first()
        if has_access else None
    )

    if message is None:
        return Response(
            {
                "success": False,
                "detail": "Message not found.",
            },
            status=404,
        )

    thread_id = message.thread_id or message.id

    messages = (
        Dmail.objects
        .select_related("sender", "receiver")
        .prefetch_related(_gallery_attachment_prefetch(account_type))
        .filter(
            thread_id=thread_id,
            mailboxes__user=identity,
            mailboxes__account_type=account_type.account_type,
        )
        .distinct()
        .order_by("created_at", "id")
    )

    def serialize_recipients(item):
        result = {"to": [], "cc": [], "bcc": []}

        sender_account = (
            item.sender_id == identity.pk
            and item.account_type == account_type.account_type
        )

        for recipient in item.recipients.select_related(
            "recipient_account__identity"
        ):
            account = recipient.recipient_account
            recipient_identity = account.identity
            kind = recipient.recipient_type

            if kind == "bcc":
                if not sender_account and account.pk != account_type.pk:
                    continue

            result[kind].append({
                "account_id": account.pk,
                "account_type": account.account_type,
                "username": recipient_identity.username,
            })

        return result

    return Response(
        {
            "success": True,
            "thread_id": str(thread_id),
            "messages": [
                {
                    "id": item.id,
                    "parent_id": item.parent_id,
                    "thread_id": str(item.thread_id) if item.thread_id else None,
                    "sender_id": str(item.sender.user_id),
                    "sender_username": item.sender.username,
                    "recipients": serialize_recipients(item),
                    "receiver_id": str(item.receiver.user_id) if item.receiver else None,
                    "receiver_username": item.receiver.username if item.receiver else None,
                    "subject": item.subject,
                    "body": item.body,
                    "gallery_attachments": _serialize_gallery_attachments(item),
                "file_attachments": _serialize_dmail_files(item),
                    "created_at": item.created_at,
                }
                for item in messages
            ],
        },
        status=200,
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_sent(request):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )

    mailboxes = (
        DmailMailbox.objects
        .filter(
            user=identity,
            folder="sent",
            account_type=account_type.account_type,
        )
        .select_related(
            "dmail",
            "dmail__sender",
            "dmail__receiver",
        )
        .prefetch_related(_dmail_mailbox_gallery_attachment_prefetch(account_type))
        .order_by("-dmail__created_at")
    )

    results = []

    for mailbox in mailboxes:
        dmail = mailbox.dmail
        receiver = dmail.receiver

        results.append(
            {
                "id": dmail.id,
                "receiver_id": str(receiver.user_id) if receiver else None,
                "receiver_name": (
                    f"{receiver.first_name} {receiver.last_name}"
                ).strip() or receiver.username or receiver.email
                if receiver
                else None,
                "receiver_username": receiver.username if receiver else None,
                "subject": dmail.subject,
                "body": dmail.body,
                "gallery_attachments": _serialize_gallery_attachments(dmail),
                "file_attachments": _serialize_dmail_files(dmail),
                "is_read": mailbox.is_read,
                "is_starred": mailbox.is_starred,
                "is_important": mailbox.is_important,
                "created_at": dmail.created_at,
            }
        )

    return Response(
        {
            "success": True,
            "folder": "sent",
            "account_type": account_type.account_type,
            "count": len(results),
            "messages": results,
        }
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_draft_save(request):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )

    receiver_value = str(request.data.get("receiver", "")).strip()
    subject = str(request.data.get("subject", "")).strip()
    body = str(request.data.get("body", "")).strip()

    receiver = None

    if receiver_value:
        from django.db.models import Q

        receiver = identity.__class__.objects.filter(
            Q(username__iexact=receiver_value)
            | Q(email__iexact=receiver_value)
        ).first()

        if receiver is None:
            return Response(
                {
                    "success": False,
                    "detail": "Receiver not found.",
                },
                status=404,
            )

        if receiver.pk == identity.pk:
            return Response(
                {
                    "success": False,
                    "detail": "You cannot send a Dmail to yourself.",
                },
                status=400,
            )

    dmail = Dmail.objects.create(
        sender=identity,
        receiver=receiver,
        account_type=account_type.account_type,
        subject=subject,
        body=body,
    )

    DmailMailbox.objects.create(
        dmail=dmail,
        user=identity,
        account_type=account_type.account_type,
        folder="draft",
        is_read=True,
    )

    return Response(
        {
            "success": True,
            "message": "Draft saved successfully.",
            "draft": {
                "id": dmail.id,
                "receiver": receiver.username if receiver else None,
                "subject": dmail.subject,
                "body": dmail.body,
                "account_type": dmail.account_type,
                "created_at": dmail.created_at,
            },
        },
        status=201,
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_draft_list(request):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )

    mailboxes = (
        DmailMailbox.objects
        .filter(
            user=identity,
            folder="draft",
            account_type=account_type.account_type,
        )
        .select_related(
            "dmail",
            "dmail__receiver",
        )
        .order_by("-dmail__created_at")
    )

    results = []

    for mailbox in mailboxes:
        dmail = mailbox.dmail
        receiver = dmail.receiver

        results.append(
            {
                "id": dmail.id,
                "receiver_id": str(receiver.user_id) if receiver else None,
                "receiver_name": (
                    f"{receiver.first_name} {receiver.last_name}"
                ).strip() or receiver.username or receiver.email
                if receiver
                else None,
                "receiver_username": receiver.username if receiver else None,
                "subject": dmail.subject,
                "body": dmail.body,
                "is_starred": mailbox.is_starred,
                "is_important": mailbox.is_important,
                "created_at": dmail.created_at,
            }
        )

    return Response(
        {
            "success": True,
            "folder": "draft",
            "account_type": account_type.account_type,
            "count": len(results),
            "drafts": results,
        }
    )


@api_view(["PATCH"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_draft_update(request, draft_id):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )

    mailbox = (
        DmailMailbox.objects
        .select_related("dmail", "dmail__receiver")
        .filter(
            dmail_id=draft_id,
            user=identity,
            folder="draft",
            account_type=account_type.account_type,
        )
        .first()
    )

    if mailbox is None:
        return Response(
            {
                "success": False,
                "detail": "Draft not found.",
            },
            status=404,
        )

    receiver_value = str(
        request.data.get("receiver", "")
    ).strip()
    subject = str(
        request.data.get("subject", "")
    ).strip()
    body = str(
        request.data.get("body", "")
    ).strip()

    receiver = None

    if receiver_value:
        from django.db.models import Q

        receiver = identity.__class__.objects.filter(
            Q(username__iexact=receiver_value)
            | Q(email__iexact=receiver_value)
        ).first()

        if receiver is None:
            return Response(
                {
                    "success": False,
                    "detail": "Receiver not found.",
                },
                status=404,
            )

        if receiver.pk == identity.pk:
            return Response(
                {
                    "success": False,
                    "detail": "You cannot send a Dmail to yourself.",
                },
                status=400,
            )

    dmail = mailbox.dmail

    dmail.receiver = receiver
    dmail.subject = subject
    dmail.body = body
    dmail.save(
        update_fields=[
            "receiver",
            "subject",
            "body",
            "updated_at",
        ]
    )

    return Response(
        {
            "success": True,
            "message": "Draft updated successfully.",
            "draft": {
                "id": dmail.id,
                "receiver": receiver.username if receiver else None,
                "subject": dmail.subject,
                "body": dmail.body,
                "account_type": dmail.account_type,
                "updated_at": dmail.updated_at,
            },
        }
    )


@api_view(["DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_draft_delete(request, draft_id):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )

    mailbox = (
        DmailMailbox.objects
        .filter(
            dmail_id=draft_id,
            user=identity,
            folder="draft",
            account_type=account_type.account_type,
        )
        .first()
    )

    if mailbox is None:
        return Response(
            {
                "success": False,
                "detail": "Draft not found.",
            },
            status=404,
        )

    dmail = mailbox.dmail
    dmail.delete()

    return Response(
        {
            "success": True,
            "message": "Draft deleted successfully.",
            "draft_id": draft_id,
        }
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def dmail_draft_send(request, draft_id):
    identity = get_authenticated_identity(request)

    if identity is None:
        return Response(
            {
                "success": False,
                "detail": "Authentication credentials were not provided.",
            },
            status=401,
        )

    account_type, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account_type is None:
        return Response(
            {
                "success": False,
                "detail": "Active account type not found.",
            },
            status=400,
        )

    mailbox = (
        DmailMailbox.objects
        .select_related("dmail", "dmail__receiver")
        .filter(
            dmail_id=draft_id,
            user=identity,
            folder="draft",
            account_type=account_type.account_type,
        )
        .first()
    )

    if mailbox is None:
        return Response(
            {
                "success": False,
                "detail": "Draft not found.",
            },
            status=404,
        )

    dmail = mailbox.dmail
    receiver = dmail.receiver

    if receiver is None:
        return Response(
            {
                "success": False,
                "detail": "Receiver is required.",
            },
            status=400,
        )

    receiver_account_type, receiver_error = (
        _resolve_dmail_mailbox_account_type(
            receiver,
            account_type.account_type,
        )
    )
    if receiver_error:
        return Response(
            {"success": False, "detail": receiver_error},
            status=400,
        )

    if not dmail.subject and not dmail.body:
        return Response(
            {
                "success": False,
                "detail": "Subject or body is required.",
            },
            status=400,
        )

    mailbox.folder = "sent"
    mailbox.is_read = True
    mailbox.save(
        update_fields=[
            "folder",
            "is_read",
            "updated_at",
        ]
    )

    DmailMailbox.objects.create(
        dmail=dmail,
        user=receiver,
        account_type=receiver_account_type,
        folder="inbox",
        is_read=False,
    )

    sender_name = (
        f"{identity.first_name} {identity.last_name}"
    ).strip() or identity.username or identity.email

    notification_message = (
        f"{sender_name} sent you a new Dmail."
    )

    if dmail.subject:
        notification_message += f" Subject: {dmail.subject}"

    create_notification(
        user=receiver,
        category="message",
        notification_type="new_dmail",
        title="New Dmail",
        message=notification_message,
        source="dmail",
        action_url="/messages",
        priority="normal",
    )

    return Response(
        {
            "success": True,
            "message": "Draft sent successfully.",
            "dmail": {
                "id": dmail.id,
                "receiver_id": str(receiver.user_id),
                "receiver_username": receiver.username,
                "receiver_email": receiver.email,
                "subject": dmail.subject,
                "created_at": dmail.created_at,
            },
        },
        status=200,
    )

# ---------------------------------------------------------------------------
# Global Language Preference API
# ---------------------------------------------------------------------------

@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def user_language_preference(request):
    preference, _ = UserLanguagePreference.objects.get_or_create(
        identity=request.user,
        defaults={"language_code": UserLanguagePreference.Language.ENGLISH},
    )

    if request.method == "PATCH":
        unknown_fields = set(request.data.keys()) - {"language_code"}
        if unknown_fields:
            return Response(
                {"detail": f"Unknown fields: {sorted(unknown_fields)}"},
                status=400,
            )

        language_code = request.data.get("language_code")
        allowed_languages = dict(UserLanguagePreference.Language.choices)

        if not isinstance(language_code, str) or language_code not in allowed_languages:
            return Response(
                {"detail": "Unsupported language. Choose 'en' or 'bn'."},
                status=400,
            )

        preference.language_code = language_code
        preference.save(update_fields=["language_code", "updated_at"])

    return Response({
        "success": True,
        "language_code": preference.language_code,
        "language_name": preference.get_language_code_display(),
    })


# ---------------------------------------------------------------------------
# Global User Font Preference API
# ---------------------------------------------------------------------------

def _font_for_language(language_code):
    fonts = PersonalFontStyle.objects.filter(
        is_enabled=True, language_support__icontains=language_code
    ).order_by("display_order", "font_name")
    preferred_key = "lora" if language_code == "en" else "noto_sans_bengali"
    return fonts.filter(font_key=preferred_key).first() or fonts.first()


def _default_typography_settings(english_font, bangla_font):
    def profile(font):
        return {"font_key": font.font_key, "color": "#111827", "size": 16, "bold": False, "italic": False}
    return {
        "en": {"primary": profile(english_font), "secondary": profile(english_font)},
        "bn": {"primary": profile(bangla_font), "secondary": profile(bangla_font)},
    }


def _font_preference_payload(request, preference):
    def font_data(font):
        return {
            "font_key": font.font_key, "font_name": font.font_name,
            "font_family": font.font_family, "font_source": font.font_source,
            "local_font_file": request.build_absolute_uri(font.local_font_file.url) if font.local_font_file else "",
            "font_weights": font.font_weights,
        }

    english_fonts = PersonalFontStyle.objects.filter(
        is_enabled=True, language_support__icontains="en"
    ).order_by("display_order", "font_name")
    bangla_fonts = PersonalFontStyle.objects.filter(
        is_enabled=True, language_support__icontains="bn"
    ).order_by("display_order", "font_name")
    settings = preference.typography_settings or _default_typography_settings(
        preference.english_font, preference.bangla_font
    )
    return {
        "success": True,
        "selected_language": preference.selected_language or "en",
        "typography_settings": settings,
        "english_font": font_data(preference.english_font),
        "bangla_font": font_data(preference.bangla_font),
        "english_fonts": [font_data(font) for font in english_fonts],
        "bangla_fonts": [font_data(font) for font in bangla_fonts],
    }


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def user_font_preference(request):
    english_default = _font_for_language("en")
    bangla_default = _font_for_language("bn")
    if english_default is None or bangla_default is None:
        return Response({"detail": "Enabled English and Bangla fonts must exist in the font registry."}, status=503)

    preference, _ = UserFontPreference.objects.get_or_create(
        identity=request.user,
        defaults={
            "english_font": english_default,
            "bangla_font": bangla_default,
            "selected_language": "en",
            "typography_settings": _default_typography_settings(english_default, bangla_default),
        },
    )
    if not preference.typography_settings:
        preference.typography_settings = _default_typography_settings(preference.english_font, preference.bangla_font)
        preference.save(update_fields=["typography_settings", "updated_at"])

    if request.method == "PATCH":
        allowed = {"english_font", "bangla_font", "selected_language", "typography_settings"}
        unknown = set(request.data.keys()) - allowed
        if unknown:
            return Response({"detail": f"Unknown fields: {sorted(unknown)}"}, status=400)

        updates = {}
        for field, lang in (("english_font", "en"), ("bangla_font", "bn")):
            if field not in request.data:
                continue
            key = request.data.get(field)
            font = PersonalFontStyle.objects.filter(
                font_key=key, is_enabled=True, language_support__icontains=lang
            ).first() if isinstance(key, str) else None
            if font is None:
                return Response({"detail": f"Invalid or disabled {field}."}, status=400)
            updates[field] = font

        if "selected_language" in request.data:
            lang = request.data.get("selected_language")
            if lang not in ("en", "bn"):
                return Response({"detail": "selected_language must be 'en' or 'bn'."}, status=400)
            updates["selected_language"] = lang

        if "typography_settings" in request.data:
            incoming = request.data.get("typography_settings")
            if not isinstance(incoming, dict):
                return Response({"detail": "typography_settings must be an object."}, status=400)
            current = preference.typography_settings or _default_typography_settings(preference.english_font, preference.bangla_font)
            merged = {"en": dict(current.get("en", {})), "bn": dict(current.get("bn", {}))}
            for lang in ("en", "bn"):
                if lang not in incoming:
                    continue
                if not isinstance(incoming[lang], dict):
                    return Response({"detail": f"{lang} settings must be an object."}, status=400)
                for role in ("primary", "secondary"):
                    if role not in incoming[lang]:
                        continue
                    profile = incoming[lang][role]
                    if not isinstance(profile, dict) or set(profile) - {"font_key", "color", "size", "bold", "italic"}:
                        return Response({"detail": f"Invalid {lang}.{role} profile fields."}, status=400)
                    candidate = {**merged[lang].get(role, {}), **profile}
                    key = candidate.get("font_key")
                    if not isinstance(key, str) or not PersonalFontStyle.objects.filter(
                        font_key=key, is_enabled=True, language_support__icontains=lang
                    ).exists():
                        return Response({"detail": f"Invalid {lang}.{role} font_key."}, status=400)
                    color = candidate.get("color")
                    if not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
                        return Response({"detail": f"Invalid {lang}.{role} color."}, status=400)
                    size = candidate.get("size")
                    if isinstance(size, bool) or not isinstance(size, int) or not 10 <= size <= 48:
                        return Response({"detail": f"{lang}.{role} size must be between 10 and 48."}, status=400)
                    if not isinstance(candidate.get("bold"), bool) or not isinstance(candidate.get("italic"), bool):
                        return Response({"detail": f"{lang}.{role} bold and italic must be boolean."}, status=400)
                    merged[lang][role] = candidate
            updates["typography_settings"] = merged

        if not updates:
            return Response({"detail": "Provide at least one font preference setting."}, status=400)
        for field, value in updates.items():
            setattr(preference, field, value)
        preference.save(update_fields=[*updates.keys(), "updated_at"])

    return Response(_font_preference_payload(request, preference))


# ---------------------------------------------------------------------------
# Animation Settings API
# ---------------------------------------------------------------------------

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def animation_registry_list(request):
    animations = get_all_animations(active_only=True)
    return Response({
        "success": True,
        "count": len(animations),
        "animations": animations,
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def animation_user_settings(request):
    account, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account is None:
        return Response({"detail": "Active account type not found."}, status=400)

    identity = account.identity

    global_setting = AnimationGlobalSetting.objects.filter(pk=1).first()
    account_setting = AnimationAccountSetting.objects.filter(
        account_type=account.account_type
    ).first()

    preference = AnimationUserPreference.objects.filter(
        identity=identity,
        account_type=account.account_type,
    ).first()

    user_preference = None
    if preference:
        user_preference = {
            "global_override": preference.global_override,
            "component_overrides": preference.component_overrides,
        }

    try:
        effective_settings = resolve_animation_settings(
            global_default=(
                global_setting.global_default if global_setting else {}
            ),
            account_default=(
                account_setting.settings if account_setting else {}
            ),
            user_preference=user_preference,
            component_type=request.query_params.get("component_type"),
            component_id=request.query_params.get("component_id"),
            user_customization_enabled=(
                global_setting.user_customization_enabled
                if global_setting else False
            ),
        )
    except ValidationError as error:
        return Response({"detail": str(error)}, status=400)

    return Response({
        "success": True,
        "account_type": account.account_type,
        "user_customization_enabled": (
            global_setting.user_customization_enabled
            if global_setting else False
        ),
        "settings": effective_settings,
        "preferences": user_preference or {
            "global_override": {},
            "component_overrides": [],
        },
    })


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def animation_user_preferences_update(request):
    account, workspace_error = resolve_active_workspace(request)

    if workspace_error:
        return workspace_error

    if account is None:
        return Response({"detail": "Active account type not found."}, status=400)

    global_setting = AnimationGlobalSetting.objects.filter(pk=1).first()

    if not global_setting or not global_setting.user_customization_enabled:
        return Response(
            {"detail": "User animation customization is disabled by admin."},
            status=403,
        )

    allowed_fields = {"global_override", "component_overrides"}
    unknown_fields = set(request.data.keys()) - allowed_fields

    if unknown_fields:
        return Response(
            {"detail": f"Unknown fields: {sorted(unknown_fields)}"},
            status=400,
        )

    if not request.data:
        return Response({"detail": "No preference fields provided."}, status=400)

    identity = account.identity

    preference, _ = AnimationUserPreference.objects.get_or_create(
        identity=identity,
        account_type=account.account_type,
    )

    try:
        if "global_override" in request.data:
            preference.global_override = validate_animation_settings(
                request.data["global_override"]
            )

        if "component_overrides" in request.data:
            preference.component_overrides = validate_component_overrides(
                request.data["component_overrides"]
            )
    except ValidationError as error:
        return Response({"detail": str(error)}, status=400)

    preference.save()

    return Response({
        "success": True,
        "account_type": account.account_type,
        "global_override": preference.global_override,
        "component_overrides": preference.component_overrides,
    })


@api_view(["GET", "PATCH"])
@permission_classes([IsDeepafyAdmin])
def animation_admin_settings(request):
    setting = AnimationGlobalSetting.objects.filter(pk=1).first()

    if request.method == "GET":
        return Response({
            "success": True,
            "global_default": (
                setting.global_default if setting else {}
            ),
            "user_customization_enabled": (
                setting.user_customization_enabled if setting else False
            ),
        })

    allowed_fields = {"global_default", "user_customization_enabled"}
    unknown_fields = set(request.data.keys()) - allowed_fields

    if unknown_fields:
        return Response(
            {"detail": f"Unknown fields: {sorted(unknown_fields)}"},
            status=400,
        )

    if not request.data:
        return Response({"detail": "No settings provided."}, status=400)

    setting, _ = AnimationGlobalSetting.objects.get_or_create(pk=1)

    try:
        if "global_default" in request.data:
            setting.global_default = validate_animation_settings(
                request.data["global_default"]
            )
    except ValidationError as error:
        return Response({"detail": str(error)}, status=400)

    if "user_customization_enabled" in request.data:
        value = request.data["user_customization_enabled"]
        if not isinstance(value, bool):
            return Response(
                {"detail": "user_customization_enabled must be a boolean."},
                status=400,
            )
        setting.user_customization_enabled = value

    setting.save()

    return Response({
        "success": True,
        "global_default": setting.global_default,
        "user_customization_enabled": setting.user_customization_enabled,
    })


@api_view(["GET", "PATCH"])
@permission_classes([IsDeepafyAdmin])
def animation_admin_account_settings(request):
    if request.method == "GET":
        settings = AnimationAccountSetting.objects.all()

        return Response({
            "success": True,
            "account_settings": [
                {
                    "account_type": item.account_type,
                    "settings": item.settings,
                }
                for item in settings
            ],
        })

    account_type = request.data.get("account_type")
    settings = request.data.get("settings")

    if (
        not isinstance(account_type, str)
        or not account_type.strip()
        or len(account_type) > 30
    ):
        return Response({"detail": "A valid account_type is required."}, status=400)

    from identity.models import AccountType

    account_type = account_type.strip()

    if account_type not in AccountType.Type.values:
        return Response({"detail": "Invalid account_type."}, status=400)

    if not isinstance(settings, dict):
        return Response({"detail": "settings must be an object."}, status=400)

    try:
        validated_settings = validate_animation_settings(settings)
    except ValidationError as error:
        return Response({"detail": str(error)}, status=400)

    account_setting, _ = AnimationAccountSetting.objects.update_or_create(
        account_type=account_type.strip(),
        defaults={"settings": validated_settings},
    )

    return Response({
        "success": True,
        "account_type": account_setting.account_type,
        "settings": account_setting.settings,
    })
