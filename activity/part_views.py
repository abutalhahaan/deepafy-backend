from core.services.part_media import (
    validate_part_media,
    save_part_media,
    serialize_part_media,
)

from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt

from .models import Activity, ActivityPart
from .services import (
    ActivityAccountError,
    resolve_active_activity_account,
    get_activity_publisher_filter,
)
from core.services.html_sanitizer import sanitize_html
from identity.permissions import require_authentication
import json


def read_json(request):
    try:
        data = json.loads(request.body)

        if not isinstance(data, dict):
            return None

        return data

    except (ValueError, TypeError):
        return None


def get_activity_account(request):
    try:
        return resolve_active_activity_account(request), None
    except ActivityAccountError as exc:
        return None, JsonResponse({"detail": str(exc)}, status=403)


def serialize_part(part):
    return {
        "id": part.id,
        "activity_id": part.activity_id,
        "title": part.title,
        "content": part.content,
        "media_ids": serialize_part_media(part),
        "position": part.position,
        "status": part.status,
        "scheduled_at": (
            part.scheduled_at.isoformat()
            if part.scheduled_at else None
        ),
        "published_at": (
            part.published_at.isoformat()
            if part.published_at else None
        ),
        "created_at": part.created_at.isoformat(),
        "updated_at": part.updated_at.isoformat(),
    }


def apply_part_data(part, data, account):
    allowed = {
        "title",
        "content",
        "media_ids",
        "status",
        "scheduled_at",
    }

    unknown = set(data) - allowed

    if unknown:
        return f"Unsupported fields: {', '.join(sorted(unknown))}"

    title = data.get("title", part.title)
    content = data.get("content", part.content)
    status = data.get("status", part.status)
    scheduled_at = part.scheduled_at

    if not isinstance(title, str) or not title.strip():
        return "Title is required."

    if len(title) > 255:
        return "Title cannot exceed 255 characters."

    if not isinstance(content, str):
        return "Invalid content."

    if status not in ActivityPart.Status.values:
        return "Invalid status."

    if "scheduled_at" in data:
        value = data["scheduled_at"]

        if value is None:
            scheduled_at = None
        elif not isinstance(value, str):
            return "Invalid scheduled_at."
        else:
            scheduled_at = parse_datetime(value)

            if scheduled_at is None:
                return "Invalid date and time."

            if timezone.is_naive(scheduled_at):
                return "Timezone is required."

    if status == ActivityPart.Status.SCHEDULED:
        if scheduled_at is None:
            return "Scheduled date and time required."

        if scheduled_at <= timezone.now():
            return "Scheduled time must be in the future."

    media_error = validate_part_media(
        part,
        data,
        account["identity"],
        account["account_type"],
    )

    if media_error:
        return media_error

    part.title = title.strip()
    part.content = sanitize_html(content)
    part.status = status

    if status == ActivityPart.Status.PUBLISHED:
        part.scheduled_at = None

        if part.published_at is None:
            part.published_at = timezone.now()

    else:
        part.published_at = None

        if status == ActivityPart.Status.DRAFT:
            part.scheduled_at = None
        else:
            part.scheduled_at = scheduled_at

    return None


def get_part_activity(account, activity_id, owner_only=False):
    publisher_filter = get_activity_publisher_filter(account)

    activities = Activity.objects.filter(id=activity_id)

    if owner_only:
        return activities.filter(**publisher_filter).first()

    from django.db.models import Q

    return activities.filter(
        Q(is_published=True) | Q(**publisher_filter)
    ).first()


def accessible_parts(activity, account):
    parts = ActivityPart.objects.filter(activity=activity)

    owner = Activity.objects.filter(
        id=activity.id,
        **get_activity_publisher_filter(account),
    ).exists()

    if not owner:
        parts = parts.filter(
            status=ActivityPart.Status.PUBLISHED,
        )

    return parts.order_by("position", "id")


@csrf_exempt
def activity_part_list_create(request, activity_id):
    account, error = get_activity_account(request)

    if error:
        return error

    if request.method == "GET":
        activity = get_part_activity(account, activity_id)

        if activity is None:
            return JsonResponse(
                {"detail": "Activity not found."},
                status=404,
            )

        return JsonResponse({
            "results": [
                serialize_part(part)
                for part in accessible_parts(activity, account)
            ],
        })

    if request.method == "POST":
        data = read_json(request)

        if data is None:
            return JsonResponse(
                {"detail": "Invalid JSON."},
                status=400,
            )

        with transaction.atomic():
            activity = Activity.objects.select_for_update().filter(
                id=activity_id,
                **get_activity_publisher_filter(account),
            ).first()

            if activity is None:
                return JsonResponse(
                    {"detail": "Activity not found."},
                    status=404,
                )

            last_part = ActivityPart.objects.filter(
                activity=activity,
            ).order_by("-position").first()

            position = (
                last_part.position + 1
                if last_part else 1
            )

            part = ActivityPart(
                activity=activity,
                position=position,
            )

            validation_error = apply_part_data(
                part,
                data,
                account,
            )

            if validation_error:
                return JsonResponse(
                    {"detail": validation_error},
                    status=400,
                )

            part.save()
            save_part_media(part)

        return JsonResponse(
            serialize_part(part),
            status=201,
        )

    return JsonResponse(
        {"detail": "Method not allowed."},
        status=405,
    )


@csrf_exempt
def activity_part_detail(request, activity_id, part_id):
    account, error = get_activity_account(request)

    if error:
        return error

    if request.method == "GET":
        activity = get_part_activity(account, activity_id)

        if activity is None:
            return JsonResponse(
                {"detail": "Activity not found."},
                status=404,
            )

        part = accessible_parts(
            activity,
            account,
        ).filter(id=part_id).first()

        if part is None:
            return JsonResponse(
                {"detail": "Part not found."},
                status=404,
            )

        return JsonResponse(serialize_part(part))

    if request.method in ("PATCH", "DELETE"):
        with transaction.atomic():
            activity = Activity.objects.select_for_update().filter(
                id=activity_id,
                **get_activity_publisher_filter(account),
            ).first()

            if activity is None:
                return JsonResponse(
                    {"detail": "Activity not found."},
                    status=404,
                )

            part = ActivityPart.objects.filter(
                id=part_id,
                activity=activity,
            ).first()

            if part is None:
                return JsonResponse(
                    {"detail": "Part not found."},
                    status=404,
                )

            if request.method == "DELETE":
                part.delete()

                return JsonResponse({
                    "detail": "Part deleted successfully.",
                })

            data = read_json(request)

            if data is None:
                return JsonResponse(
                    {"detail": "Invalid JSON."},
                    status=400,
                )

            validation_error = apply_part_data(
                part,
                data,
                account,
            )

            if validation_error:
                return JsonResponse(
                    {"detail": validation_error},
                    status=400,
                )

            part.save()
            save_part_media(part)

        return JsonResponse(serialize_part(part))

    return JsonResponse(
        {"detail": "Method not allowed."},
        status=405,
    )


@csrf_exempt
def activity_part_reorder(request, activity_id):
    account, error = get_activity_account(request)

    if error:
        return error

    if request.method != "POST":
        return JsonResponse(
            {"detail": "Method not allowed."},
            status=405,
        )

    data = read_json(request)

    if data is None or set(data) != {"part_ids"}:
        return JsonResponse(
            {"detail": "part_ids is required."},
            status=400,
        )

    part_ids = data["part_ids"]

    if (
        not isinstance(part_ids, list)
        or any(type(i) is not int or i < 1 for i in part_ids)
        or len(part_ids) != len(set(part_ids))
    ):
        return JsonResponse(
            {"detail": "Invalid part IDs."},
            status=400,
        )

    with transaction.atomic():
        activity = Activity.objects.select_for_update().filter(
            id=activity_id,
            **get_activity_publisher_filter(account),
        ).first()

        if activity is None:
            return JsonResponse(
                {"detail": "Activity not found."},
                status=404,
            )

        parts = list(
            ActivityPart.objects.filter(activity=activity)
        )

        if set(part_ids) != {part.id for part in parts}:
            return JsonResponse(
                {"detail": "All activity parts must be included."},
                status=400,
            )

        offset = max(
            [part.position for part in parts],
            default=0,
        ) + len(parts) + 1

        for index, part in enumerate(parts, 1):
            part.position = offset + index

        ActivityPart.objects.bulk_update(
            parts,
            ["position"],
        )

        parts_by_id = {
            part.id: part
            for part in parts
        }

        ordered = []

        for position, part_id in enumerate(part_ids, 1):
            part = parts_by_id[part_id]
            part.position = position
            ordered.append(part)

        ActivityPart.objects.bulk_update(
            ordered,
            ["position"],
        )

    return JsonResponse({
        "detail": "Parts reordered successfully.",
        "part_ids": part_ids,
    })
