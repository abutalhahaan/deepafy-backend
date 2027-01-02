from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from activity.models import Activity, ActivityPart
from blogs.models import Blog, BlogPart


def due_ids(model, now, **filters):
    return list(
        model.objects.filter(
            scheduled_at__lte=now,
            **filters,
        )
        .order_by("scheduled_at", "id")
        .values_list("id", flat=True)
    )


def publish_blogs(now):
    count = 0

    for pk in due_ids(Blog, now, is_published=False):
        with transaction.atomic():
            blog = Blog.objects.select_for_update().filter(
                pk=pk,
                is_published=False,
                scheduled_at__lte=now,
            ).first()

            if blog is None:
                continue

            blog.is_published = True
            blog.scheduled_at = None
            blog.published_at = now
            blog.save(update_fields=[
                "is_published",
                "scheduled_at",
                "published_at",
                "updated_at",
            ])

            count += 1

    return count


def publish_activities_and_parts(now):
    activity_count = 0
    part_count = 0

    for pk in due_ids(Activity, now, is_published=False):
        with transaction.atomic():
            activity = Activity.objects.select_for_update().filter(
                pk=pk,
                is_published=False,
                scheduled_at__lte=now,
            ).first()

            if activity is None:
                continue

            parts = list(
                ActivityPart.objects.select_for_update()
                .filter(
                    activity=activity,
                    status="scheduled",
                    scheduled_at__lte=now,
                )
                .order_by("id")
            )

            activity.is_published = True
            activity.scheduled_at = None
            activity.published_at = now
            activity.save(update_fields=[
                "is_published",
                "scheduled_at",
                "published_at",
                "updated_at",
            ])

            for part in parts:
                part.status = "published"
                part.scheduled_at = None
                part.published_at = now
                part.save(update_fields=[
                    "status",
                    "scheduled_at",
                    "published_at",
                    "updated_at",
                ])

            activity_count += 1
            part_count += len(parts)

    return activity_count, part_count


def publish_activities(now):
    activity_count, _ = publish_activities_and_parts(now)
    return activity_count


def publish_parts(part_model, parent_model, parent_field, now):
    count = 0

    for pk in due_ids(part_model, now, status="scheduled"):
        with transaction.atomic():
            part = part_model.objects.filter(pk=pk).first()

            if part is None:
                continue

            parent_id = getattr(part, f"{parent_field}_id")

            parent = parent_model.objects.select_for_update().filter(
                pk=parent_id,
                is_published=True,
            ).first()

            if parent is None:
                continue

            part = part_model.objects.select_for_update().filter(
                pk=pk,
                status="scheduled",
                scheduled_at__lte=now,
            ).first()

            if part is None:
                continue

            part.status = "published"
            part.scheduled_at = None
            part.published_at = now
            part.save(update_fields=[
                "status",
                "scheduled_at",
                "published_at",
                "updated_at",
            ])

            count += 1

    return count


class Command(BaseCommand):
    help = "Publish scheduled Blogs, Activities and their Parts."

    def handle(self, *args, **options):
        now = timezone.now()

        blog_count = publish_blogs(now)

        activity_count, parent_part_count = (
            publish_activities_and_parts(now)
        )

        results = {
            "Blogs": blog_count,
            "Activities": activity_count,
            "Blog Parts": publish_parts(
                BlogPart, Blog, "blog", now
            ),
            "Activity Parts": parent_part_count + publish_parts(
                ActivityPart, Activity, "activity", now
            ),
        }

        for name, count in results.items():
            self.stdout.write(f"{name}: {count} published")
