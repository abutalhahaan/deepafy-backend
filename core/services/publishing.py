from django.utils import timezone
from django.utils.dateparse import parse_datetime


def apply_publish_state(instance, data):
    has_schedule = "scheduled_at" in data
    has_publish = "is_published" in data

    if has_publish and type(data["is_published"]) is not bool:
        return "is_published must be true or false."

    if has_schedule:
        value = data["scheduled_at"]

        if value is None:
            instance.scheduled_at = None

            if not has_publish:
                instance.is_published = False

        else:
            if not isinstance(value, str):
                return "Invalid scheduled_at."

            try:
                scheduled_at = parse_datetime(value)
            except (TypeError, ValueError, OverflowError):
                return "Invalid scheduled_at."

            if scheduled_at is None:
                return "Invalid scheduled_at."

            if timezone.is_naive(scheduled_at):
                return "scheduled_at must include timezone."

            if scheduled_at <= timezone.now():
                return "scheduled_at must be in the future."

            if data.get("is_published") is True:
                return "Cannot publish immediately and schedule together."

            instance.scheduled_at = scheduled_at
            instance.is_published = False

    elif has_publish:
        instance.is_published = data["is_published"]
        instance.scheduled_at = None

    if instance.is_published and instance.published_at is None:
        instance.published_at = timezone.now()

    return None
