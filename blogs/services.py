from django.contrib.contenttypes.models import ContentType
from django.utils.html import escape

from activity.models import Activity
from blogs.models import Blog


def sync_blog_activity(blog):
    if not blog.activity_id:
        return None

    activity = blog.activity
    activity.content = escape(blog.title)
    activity.save(update_fields=["content", "updated_at"])

    return activity


def prepare_blog_activity(blog):
    if blog.activity_id:
        activity = blog.activity
        activity.content = escape(blog.title)
        return activity

    owner = blog.owner

    if owner is None and blog.author_id:
        owner = blog.author
        owner_content_type = ContentType.objects.get_for_model(
            owner,
            for_concrete_model=False,
        )
        owner_object_id = owner.pk
    elif owner is not None and blog.owner_content_type_id:
        owner_content_type = blog.owner_content_type
        owner_object_id = blog.owner_object_id
    else:
        raise ValueError("Blog owner is not configured.")

    owner_model = owner_content_type.model
    identity = owner.identity

    if owner_model == "personalaccount":
        personal_account = owner
        institution = None
        category = Activity.ActivityCategory.PERSONAL
    elif owner_model == "institutionprofile":
        personal_account = None
        institution = owner
        category = Activity.ActivityCategory.EDUCATION
    else:
        raise ValueError("Unsupported blog owner type.")

    return Activity(
        personal_account=personal_account,
        institution=institution,
        publisher_content_type=owner_content_type,
        publisher_object_id=str(owner_object_id),
        created_by=identity,
        category=category,
        activity_type="blog",
        content=escape(blog.title),
        is_published=False,
    )


def apply_blog_publish_state(blog, data):
    from core.services.publishing import apply_publish_state

    return apply_publish_state(blog, data)
