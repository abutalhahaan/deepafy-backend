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

from .models import Blog, BlogPart
from .views import (
    get_blog_access,
    get_blog_owner_filter,
    is_blog_owner,
    visible_blogs,
    read_json,
)

from core.services.html_sanitizer import sanitize_html


def serialize_part(part):
    return {
        "id": part.id,
        "blog_id": part.blog_id,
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


def apply_part_data(part, data, access=None):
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

    if not isinstance(title, str):
        return "Invalid subtitle."

    if len(title) > 255:
        return "Title cannot exceed 255 characters."

    if not isinstance(content, str):
        return "Invalid content."

    if status not in BlogPart.Status.values:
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

    if status == BlogPart.Status.SCHEDULED:
        if scheduled_at is None:
            return "Scheduled date and time required."

        if scheduled_at <= timezone.now():
            return "Scheduled time must be in the future."

    if access is None:
        if part.blog.author is None:
            return "Blog owner workspace not found."
        media_identity = part.blog.author.identity
        media_account_type = "personal"
    else:
        media_identity = access["identity"]
        media_account_type = access["account_type"]

    media_error = validate_part_media(
        part,
        data,
        media_identity,
        media_account_type,
    )

    if media_error:
        return media_error

    part.title = title.strip()
    part.content = sanitize_html(content)
    part.status = status

    if status == BlogPart.Status.PUBLISHED:
        part.scheduled_at = None

        if part.published_at is None:
            part.published_at = timezone.now()

    else:
        part.published_at = None

        if status == BlogPart.Status.DRAFT:
            part.scheduled_at = None
        else:
            part.scheduled_at = scheduled_at

    return None


def get_part_blog(access, blog_id, owner_only=False):
    if owner_only:
        return Blog.objects.filter(
            get_blog_owner_filter(access),
            id=blog_id,
        ).first()

    return visible_blogs(access).filter(
        id=blog_id,
    ).first()


def accessible_parts(blog, access):
    parts = BlogPart.objects.filter(blog=blog)

    if not is_blog_owner(blog, access):
        parts = parts.filter(
            status=BlogPart.Status.PUBLISHED,
        )

    return parts.order_by("position", "id")


@csrf_exempt
def blog_part_list_create(request, blog_id):
    access, error = get_blog_access(request)

    if error:
        return error

    if request.method == "GET":
        blog = get_part_blog(access, blog_id)

        if blog is None:
            return JsonResponse(
                {"detail": "Blog not found."},
                status=404,
            )

        return JsonResponse({
            "results": [
                serialize_part(part)
                for part in accessible_parts(blog, access)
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
            blog = Blog.objects.select_for_update().filter(
                get_blog_owner_filter(access),
                id=blog_id,
            ).first()

            if blog is None:
                return JsonResponse(
                    {"detail": "Blog not found."},
                    status=404,
                )

            last_part = BlogPart.objects.filter(
                blog=blog,
            ).order_by("-position").first()

            position = (
                last_part.position + 1
                if last_part else 1
            )

            part = BlogPart(
                blog=blog,
                position=position,
            )

            validation_error = apply_part_data(
                part,
                data,
                access,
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
def blog_part_activity_share(request, blog_id, part_id):
    from .part_sharing import share_blog_part_to_activity

    if request.method != "POST":
        return JsonResponse(
            {"detail": "Method not allowed."},
            status=405,
        )

    access, error = get_blog_access(request)

    if error:
        return error

    data = read_json(request)

    if data is None:
        return JsonResponse(
            {"detail": "Invalid JSON."},
            status=400,
        )

    try:
        activity, part, created = (
            share_blog_part_to_activity(
                access,
                blog_id,
                part_id,
                data,
            )
        )

    except (Blog.DoesNotExist, BlogPart.DoesNotExist):
        return JsonResponse(
            {"detail": "Blog or Part not found."},
            status=404,
        )

    except ValueError as exc:
        return JsonResponse(
            {"detail": str(exc)},
            status=400,
        )

    return JsonResponse(
        {
            "activity_id": activity.id,
            "activity_part_id": part.id,
            "blog_part_id": part.blog_part_id,
            "status": part.status,
            "scheduled_at": (
                part.scheduled_at.isoformat()
                if part.scheduled_at else None
            ),
        },
        status=201 if created else 200,
    )


@csrf_exempt
def blog_part_detail(request, blog_id, part_id):
    access, error = get_blog_access(request)

    if error:
        return error

    if request.method == "GET":
        blog = get_part_blog(access, blog_id)

        if blog is None:
            return JsonResponse({"detail": "Blog not found."}, status=404)

        part = accessible_parts(blog, access).filter(id=part_id).first()

        if part is None:
            return JsonResponse({"detail": "Part not found."}, status=404)

        return JsonResponse(serialize_part(part))

    if request.method not in ("PATCH", "DELETE"):
        return JsonResponse(
            {"detail": "Method not allowed."},
            status=405,
        )

    with transaction.atomic():
        blog = Blog.objects.select_for_update().filter(
            get_blog_owner_filter(access),
            id=blog_id,
        ).first()

        if blog is None:
            return JsonResponse({"detail": "Blog not found."}, status=404)

        part = BlogPart.objects.select_for_update().filter(
            blog=blog,
            id=part_id,
        ).first()

        if part is None:
            return JsonResponse({"detail": "Part not found."}, status=404)

        if request.method == "DELETE":
            part.delete()
            return JsonResponse({"detail": "Part deleted."})

        data = read_json(request)

        if data is None:
            return JsonResponse({"detail": "Invalid JSON."}, status=400)

        validation_error = apply_part_data(part, data, access)

        if validation_error:
            return JsonResponse(
                {"detail": validation_error},
                status=400,
            )

        part.save()
        save_part_media(part)

    return JsonResponse(serialize_part(part))


@csrf_exempt
def blog_part_reorder(request, blog_id):
    if request.method != "POST":
        return JsonResponse(
            {"detail": "Method not allowed."},
            status=405,
        )

    access, error = get_blog_access(request)

    if error:
        return error

    data = read_json(request)

    if data is None:
        return JsonResponse({"detail": "Invalid JSON."}, status=400)

    part_ids = data.get("part_ids")

    if (
        not isinstance(part_ids, list)
        or not part_ids
        or any(type(part_id) is not int or part_id <= 0 for part_id in part_ids)
        or len(part_ids) != len(set(part_ids))
    ):
        return JsonResponse(
            {"detail": "Invalid part_ids."},
            status=400,
        )

    with transaction.atomic():
        blog = Blog.objects.select_for_update().filter(
            get_blog_owner_filter(access),
            id=blog_id,
        ).first()

        if blog is None:
            return JsonResponse({"detail": "Blog not found."}, status=404)

        parts = list(
            BlogPart.objects.select_for_update().filter(
                blog=blog,
            ).order_by("position", "id")
        )

        existing_ids = {part.id for part in parts}

        if len(part_ids) != len(parts) or set(part_ids) != existing_ids:
            return JsonResponse(
                {"detail": "Part IDs must include every part in this blog exactly once."},
                status=400,
            )

        if parts:
            offset = max(part.position for part in parts) + len(parts) + 1

            for part in parts:
                part.position += offset

            BlogPart.objects.bulk_update(parts, ["position"])

            position_by_id = {
                part_id: position
                for position, part_id in enumerate(part_ids, start=1)
            }

            for part in parts:
                part.position = position_by_id[part.id]

            BlogPart.objects.bulk_update(parts, ["position"])

    return JsonResponse({"detail": "Parts reordered."})
