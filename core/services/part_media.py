from django.db.models import Prefetch, Q

from gallery.models import GalleryMedia
from identity.models import AccountType


def public_media_filter():
    return (
        Q(media__privacy="public")
        & (
            Q(media__album__isnull=True)
            | Q(media__album__privacy="public")
        )
    )


def validate_part_media(part, data, identity, account_type):
    if "media_ids" not in data:
        return None

    media_ids = data["media_ids"]

    if (
        not isinstance(media_ids, list)
        or len(media_ids) > 100
        or any(type(i) is not int or i < 1 for i in media_ids)
        or len(set(media_ids)) != len(media_ids)
    ):
        return "Select up to 100 unique valid images."

    workspace = AccountType.objects.filter(
        identity=identity,
        account_type=account_type,
        is_active=True,
    ).first()

    if workspace is None:
        return "Active gallery workspace not found."

    owned_ids = set(
        GalleryMedia.objects.filter(
            Q(album__isnull=True)
            | Q(album__privacy="public"),
            owner=workspace,
            privacy="public",
            id__in=media_ids,
        ).values_list("id", flat=True)
    )

    if owned_ids != set(media_ids):
        return "Only your own public gallery images can be attached."

    part._new_media_ids = media_ids

    return None


def save_part_media(part):
    media_ids = getattr(part, "_new_media_ids", None)

    if media_ids is None:
        return

    model = part.media_links.model

    part.media_links.all().delete()

    model.objects.bulk_create([
        model(
            part=part,
            media_id=media_id,
            position=position,
        )
        for position, media_id in enumerate(media_ids)
    ])


def prefetch_part_media(queryset):
    link_model = queryset.model._meta.get_field(
        "media_links"
    ).related_model

    return queryset.prefetch_related(
        Prefetch(
            "media_links",
            queryset=link_model.objects.filter(
                public_media_filter()
            ).order_by("position", "id"),
            to_attr="_visible_media_links",
        )
    )


def serialize_part_media(part):
    if hasattr(part, "_visible_media_links"):
        links = part._visible_media_links
    else:
        links = part.media_links.filter(
            public_media_filter()
        ).order_by("position", "id")

    return [link.media_id for link in links]
