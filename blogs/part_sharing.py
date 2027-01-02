from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from activity.models import Activity, ActivityPart
from activity.part_views import apply_part_data
from blogs.models import Blog, BlogPart
from core.services.part_media import (
    save_part_media,
    serialize_part_media,
)
from core.services.publishing import apply_publish_state


@transaction.atomic
def share_blog_part_to_activity(
    access,
    blog_id,
    part_id,
    data,
):
    from blogs.access import get_blog_owner_filter

    blog = Blog.objects.select_for_update().filter(
        get_blog_owner_filter(access),
        id=blog_id,
    ).first()

    if blog is None:
        raise Blog.DoesNotExist

    source = BlogPart.objects.select_for_update().get(
        id=part_id,
        blog=blog,
    )

    allowed = {"status", "scheduled_at"}

    if set(data) - allowed:
        raise ValueError("Unsupported sharing fields.")

    status = data.get("status")

    if status is None:
        status = (
            ActivityPart.Status.SCHEDULED
            if data.get("scheduled_at") is not None
            else ActivityPart.Status.PUBLISHED
        )

    if status not in ActivityPart.Status.values:
        raise ValueError("Invalid status.")

    scheduled_at = data.get("scheduled_at")

    if (
        status != ActivityPart.Status.SCHEDULED
        and scheduled_at is not None
    ):
        raise ValueError(
            "scheduled_at requires scheduled status."
        )

    part = ActivityPart.objects.filter(
        blog_part=source,
    ).first()

    created = part is None

    if created:
        account = access["account"]
        account_type = access["account_type"]

        if account_type == "personal":
            personal_account = account
            institution = None
            category = Activity.ActivityCategory.PERSONAL
        elif account_type == "institution":
            personal_account = None
            institution = account
            category = Activity.ActivityCategory.EDUCATION
        else:
            raise ValueError("Unsupported Activity publisher.")

        activity = Activity(
            personal_account=personal_account,
            institution=institution,
            publisher_content_type=access["content_type"],
            publisher_object_id=str(access["owner_object_id"]),
            created_by=access["identity"],
            category=category,
            activity_type="blog",
            content="",
            is_published=False,
        )

        part = ActivityPart(
            activity=activity,
            blog_part=source,
            position=1,
        )

    else:
        activity = Activity.objects.select_for_update().get(
            id=part.activity_id,
        )

    part_error = apply_part_data(
        part,
        {
            "title": source.title or f"Part {source.position}",
            "content": source.content,
            "media_ids": serialize_part_media(source),
            "status": status,
            "scheduled_at": scheduled_at,
        },
        {
            "identity": access["identity"],
            "account_type": access["account_type"],
        },
    )

    if part_error:
        raise ValueError(part_error)

    publish_data = (
        {"scheduled_at": scheduled_at}
        if status == ActivityPart.Status.SCHEDULED
        else {
            "is_published": (
                status == ActivityPart.Status.PUBLISHED
            )
        }
    )

    activity_error = apply_publish_state(
        activity,
        publish_data,
    )

    if activity_error:
        raise ValueError(activity_error)

    activity.save()
    part.save()
    save_part_media(part)

    return activity, part, created
