from django.core.exceptions import PermissionDenied
from django.db import transaction

from core.services.image_processor import process_image

from .models import (
    GalleryAlbum,
    GalleryMedia,
    GalleryPrivacy,
)


def create_album(
    owner,
    name,
    description="",
    privacy=GalleryPrivacy.PUBLIC,
):
    album = GalleryAlbum(
        owner=owner,
        name=name,
        description=description,
        privacy=privacy,
    )
    album.full_clean()
    album.save()
    return album


def update_album(
    owner,
    album_id,
    name=None,
    description=None,
    privacy=None,
):
    album = GalleryAlbum.objects.get(
        id=album_id,
        owner=owner,
    )

    if name is not None:
        album.name = name

    if description is not None:
        album.description = description

    if privacy is not None:
        album.privacy = privacy

    album.full_clean()
    album.save()

    return album


def get_gallery(owner, viewer=None):
    albums = GalleryAlbum.objects.filter(
        owner=owner,
    )

    media = GalleryMedia.objects.filter(
        owner=owner,
    )

    if viewer != owner:
        albums = albums.filter(
            privacy=GalleryPrivacy.PUBLIC,
        )

        media = media.filter(
            privacy=GalleryPrivacy.PUBLIC,
        ).exclude(
            album__privacy=GalleryPrivacy.PRIVATE,
        )

    return {
        "albums": albums,
        "media": media,
    }


def get_album_photos(owner, album_id, viewer=None):
    album = GalleryAlbum.objects.get(
        id=album_id,
        owner=owner,
    )

    if (
        viewer != owner
        and album.privacy == GalleryPrivacy.PRIVATE
    ):
        raise PermissionDenied(
            "This album is private."
        )

    media = GalleryMedia.objects.filter(
        owner=owner,
        album=album,
    )

    if viewer != owner:
        media = media.filter(
            privacy=GalleryPrivacy.PUBLIC,
        )

    return media



def upload_photo(
    owner,
    uploaded_file,
    album_id=None,
    caption="",
    privacy=GalleryPrivacy.PUBLIC,
):
    album = None

    if album_id is not None:
        album = GalleryAlbum.objects.get(
            id=album_id,
            owner=owner,
        )

    photo = GalleryMedia(
        owner=owner,
        album=album,
        caption=caption,
        privacy=privacy,
    )

    processed_file = process_image(
        uploaded_file,
        preset="gallery",
    )

    photo.file = processed_file

    try:
        photo.save()
    except Exception:
        if photo.file._committed and photo.file.name:
            photo.file.storage.delete(photo.file.name)
        raise

    return photo


def update_photo(
    owner,
    photo_id,
    caption=None,
    privacy=None,
):
    photo = GalleryMedia.objects.get(
        id=photo_id,
        owner=owner,
    )

    if caption is not None:
        photo.caption = caption

    if privacy is not None:
        photo.privacy = privacy

    photo.save()

    return photo





@transaction.atomic
def move_photos(owner, photo_ids, album_id=None):
    if (
        not isinstance(photo_ids, list)
        or not photo_ids
        or len(photo_ids) > 100
        or any(
            isinstance(item, bool)
            or not isinstance(item, int)
            or item < 1
            for item in photo_ids
        )
        or len(set(photo_ids)) != len(photo_ids)
    ):
        raise ValidationError("Select 1 to 100 valid photos.")

    album = None

    if album_id is not None:
        if (
            isinstance(album_id, bool)
            or not isinstance(album_id, int)
            or album_id < 1
        ):
            raise ValidationError("Invalid album.")

        album = GalleryAlbum.objects.get(
            id=album_id,
            owner=owner,
        )

    photos = list(
        GalleryMedia.objects.select_for_update()
        .filter(owner=owner, id__in=photo_ids)
        .order_by("id")
    )

    if len(photos) != len(photo_ids):
        raise ValidationError(
            "One or more photos are unavailable."
        )

    for photo in photos:
        photo.album = album
        photo.full_clean()
        photo.save()

    return photos


def delete_gallery_files(files):
    for storage, name in files:
        if name:
            storage.delete(name)


@transaction.atomic
def delete_photo(owner, photo_id):
    photo = GalleryMedia.objects.select_for_update().get(
        id=photo_id,
        owner=owner,
    )

    files = [
        (photo.file.storage, photo.file.name)
    ]

    photo.delete()

    transaction.on_commit(
        lambda: delete_gallery_files(files)
    )


@transaction.atomic
def delete_album(owner, album_id):
    album = GalleryAlbum.objects.select_for_update().get(
        id=album_id,
        owner=owner,
    )

    photos = GalleryMedia.objects.select_for_update().filter(
        album=album
    )

    files = [
        (photo.file.storage, photo.file.name)
        for photo in photos
    ]

    album.delete()

    transaction.on_commit(
        lambda: delete_gallery_files(files)
    )


@transaction.atomic
def delete_photos(owner, photo_ids):
    if (
        not isinstance(photo_ids, list)
        or not photo_ids
        or len(photo_ids) > 100
        or any(
            isinstance(item, bool)
            or not isinstance(item, int)
            or item < 1
            for item in photo_ids
        )
        or len(set(photo_ids)) != len(photo_ids)
    ):
        raise ValidationError(
            "Select 1 to 100 valid photos."
        )

    photos = list(
        GalleryMedia.objects.select_for_update()
        .filter(owner=owner, id__in=photo_ids)
        .order_by("id")
    )

    if len(photos) != len(photo_ids):
        raise ValidationError(
            "One or more photos are unavailable."
        )

    files = [
        (photo.file.storage, photo.file.name)
        for photo in photos
    ]

    for photo in photos:
        photo.delete()

    transaction.on_commit(
        lambda: delete_gallery_files(files)
    )

    return len(photos)
