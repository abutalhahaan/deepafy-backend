from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q

from core.models import GalleryAttachment
from gallery.models import GalleryMedia


def validate_gallery_photos(sender_account, photo_ids):
    if not isinstance(photo_ids, list) or not photo_ids:
        raise ValidationError("Select at least one photo.")

    if len(photo_ids) > 100:
        raise ValidationError("Maximum 100 photos are allowed.")

    if any(type(photo_id) is not int for photo_id in photo_ids):
        raise ValidationError("Invalid photo ID.")

    if len(set(photo_ids)) != len(photo_ids):
        raise ValidationError("Duplicate photos are not allowed.")

    photos = GalleryMedia.objects.filter(
        owner=sender_account,
        id__in=photo_ids,
    )

    photo_map = {photo.id: photo for photo in photos}

    if len(photo_map) != len(photo_ids):
        raise PermissionDenied(
            "One or more photos are unavailable."
        )

    return [photo_map[photo_id] for photo_id in photo_ids]


@transaction.atomic
def create_gallery_attachments(
    sender_account,
    recipient_account,
    photo_ids,
    message=None,
    dmail=None,
):
    if (message is None) == (dmail is None):
        raise ValidationError(
            "Exactly one attachment channel is required."
        )

    if not sender_account.is_active or not recipient_account.is_active:
        raise PermissionDenied("Account is inactive.")

    channel = message if message is not None else dmail

    if channel.sender_id != sender_account.identity_id:
        raise PermissionDenied("Invalid attachment sender.")

    if message is not None:
        if channel.receiver_id != recipient_account.identity_id:
            raise PermissionDenied("Invalid message recipient.")
    else:
        if not dmail.recipients.filter(
            recipient_account=recipient_account
        ).exists():
            raise PermissionDenied("Invalid Dmail recipient.")

    photos = validate_gallery_photos(
        sender_account,
        photo_ids,
    )

    attachments = [
        GalleryAttachment(
            photo=photo,
            sender_account=sender_account,
            recipient_account=recipient_account,
            message=message,
            dmail=dmail,
        )
        for photo in photos
    ]

    return GalleryAttachment.objects.bulk_create(
        attachments
    )


def get_attachment_photo(attachment_id, viewer_account):
    if not viewer_account.is_active:
        raise PermissionDenied("Account is inactive.")

    attachment = GalleryAttachment.objects.select_related(
        "photo"
    ).filter(
        Q(sender_account=viewer_account)
        | Q(recipient_account=viewer_account)
        | Q(dmail__recipients__recipient_account=viewer_account),
        id=attachment_id,
    ).first()

    if attachment is None:
        raise PermissionDenied(
            "Attachment is unavailable."
        )

    return attachment.photo
