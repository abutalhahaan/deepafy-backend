from pathlib import Path
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import models

from core.services.protected_storage import ProtectedMediaStorage
from identity.models import AccountType


class GalleryPrivacy(models.TextChoices):
    PUBLIC = "public", "Public"
    PRIVATE = "private", "Private"


def gallery_photo_path(instance, filename):
    extension = Path(filename).suffix.lower()
    return (
        f"gallery/{instance.owner_id}/photos/"
        f"{uuid4().hex}{extension}"
    )


class GalleryAlbum(models.Model):
    owner = models.ForeignKey(
        AccountType,
        on_delete=models.CASCADE,
        related_name="gallery_albums",
    )

    name = models.CharField(max_length=255)

    description = models.TextField(blank=True)

    privacy = models.CharField(
        max_length=20,
        choices=GalleryPrivacy.choices,
        default=GalleryPrivacy.PUBLIC,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.name


class GalleryMedia(models.Model):
    owner = models.ForeignKey(
        AccountType,
        on_delete=models.CASCADE,
        related_name="gallery_media",
    )

    album = models.ForeignKey(
        GalleryAlbum,
        on_delete=models.CASCADE,
        related_name="media",
        null=True,
        blank=True,
    )

    file = models.ImageField(
        upload_to=gallery_photo_path,
        storage=ProtectedMediaStorage(),
    )

    caption = models.TextField(blank=True)

    privacy = models.CharField(
        max_length=20,
        choices=GalleryPrivacy.choices,
        default=GalleryPrivacy.PUBLIC,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def clean(self):
        super().clean()

        if (
            self.album_id
            and self.album.owner_id != self.owner_id
        ):
            raise ValidationError(
                {
                    "album": (
                        "Album and media must have "
                        "the same owner."
                    )
                }
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Gallery photo {self.pk}"
