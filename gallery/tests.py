from django.core.exceptions import ValidationError
from django.test import TestCase

from core.services.protected_storage import ProtectedMediaStorage
from identity.models import AccountType, UserIdentity

from .models import (
    GalleryAlbum,
    GalleryMedia,
    GalleryPrivacy,
    gallery_photo_path,
)


class GalleryModelTests(TestCase):
    def setUp(self):
        self.personal_identity = (
            UserIdentity.objects.create(
                username="gallery_personal",
                email="gallery_personal@example.com",
            )
        )

        self.institution_identity = (
            UserIdentity.objects.create(
                username="gallery_institution",
                email="gallery_institution@example.com",
            )
        )

        self.personal = AccountType.objects.create(
            identity=self.personal_identity,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
        )

        self.institution = AccountType.objects.create(
            identity=self.institution_identity,
            account_type=AccountType.Type.INSTITUTION,
            is_primary=True,
        )

        self.album = GalleryAlbum.objects.create(
            owner=self.personal,
            name="My Photos",
        )

    def test_album_default_privacy(self):
        self.assertEqual(
            self.album.privacy,
            GalleryPrivacy.PUBLIC,
        )

    def test_album_private_privacy(self):
        self.album.privacy = GalleryPrivacy.PRIVATE
        self.album.full_clean()

        self.assertEqual(
            self.album.privacy,
            "private",
        )

    def test_media_can_exist_without_album(self):
        media = GalleryMedia(
            owner=self.personal,
        )

        self.assertIsNone(media.album)

    def test_media_rejects_other_account_album(self):
        media = GalleryMedia(
            owner=self.institution,
            album=self.album,
        )

        with self.assertRaises(ValidationError):
            media.clean()

    def test_protected_storage(self):
        storage = GalleryMedia._meta.get_field(
            "file"
        ).storage

        self.assertIsInstance(
            storage,
            ProtectedMediaStorage,
        )

    def test_photo_path_is_account_scoped(self):
        media = GalleryMedia(
            owner=self.personal,
        )

        path = gallery_photo_path(
            media,
            "photo.jpg",
        )

        self.assertTrue(
            path.startswith(
                f"gallery/{self.personal.pk}/photos/"
            )
        )

    def test_account_galleries_are_separate(self):
        institution_album = GalleryAlbum.objects.create(
            owner=self.institution,
            name="Institution Photos",
        )

        self.assertNotEqual(
            self.album.owner_id,
            institution_album.owner_id,
        )
