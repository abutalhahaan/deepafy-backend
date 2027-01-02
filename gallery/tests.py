import json
from gallery.services import upload_photo, update_photo
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from core.services.protected_storage import ProtectedMediaStorage
from identity.models import AccountType, UserIdentity

from .services import (
    create_album,
    get_album_photos,
    update_album,
)

from .models import (
    GalleryAlbum,
    GalleryMedia,
    GalleryPrivacy,
    gallery_photo_path,
)


class GalleryModelTests(TestCase):

    def make_image(self):
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        buffer = BytesIO()

        Image.new(
            "RGB",
            (1200, 800),
            "blue"
        ).save(buffer, format="JPEG")

        return SimpleUploadedFile(
            "gallery_test.jpg",
            buffer.getvalue(),
            content_type="image/jpeg"
        )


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


    def make_photo(
        self,
        owner,
        album=None,
        privacy=GalleryPrivacy.PUBLIC,
        caption="Test Photo",
    ):
        if not hasattr(self, "gallery_test_storage"):
            temp_dir = TemporaryDirectory()
            self.addCleanup(temp_dir.cleanup)

            storage = FileSystemStorage(
                location=temp_dir.name,
            )

            field = GalleryMedia._meta.get_field("file")
            storage_patch = patch.object(
                field,
                "storage",
                storage,
            )

            storage_patch.start()
            self.addCleanup(storage_patch.stop)
            self.gallery_test_storage = storage

        buffer = BytesIO()
        Image.new("RGB", (10, 10), "blue").save(
            buffer,
            format="JPEG",
        )

        return GalleryMedia.objects.create(
            owner=owner,
            album=album,
            caption=caption,
            privacy=privacy,
            file=SimpleUploadedFile(
                "test.jpg",
                buffer.getvalue(),
                content_type="image/jpeg",
            ),
        )

    def test_save_rejects_other_account_album(self):
        with self.assertRaises(ValidationError):
            self.make_photo(
                owner=self.institution,
                album=self.album,
            )

    def test_create_album_service(self):
        album = create_album(
            owner=self.personal,
            name="Travel Photos",
            description="My travel gallery",
            privacy=GalleryPrivacy.PUBLIC,
        )

        self.assertEqual(album.owner, self.personal)
        self.assertEqual(album.name, "Travel Photos")
        self.assertTrue(
            GalleryAlbum.objects.filter(
                pk=album.pk,
            ).exists()
        )

    def test_update_album_service(self):
        album = update_album(
            owner=self.personal,
            album_id=self.album.pk,
            name="Updated Album",
            privacy=GalleryPrivacy.PRIVATE,
        )

        album.refresh_from_db()

        self.assertEqual(album.name, "Updated Album")
        self.assertEqual(
            album.privacy,
            GalleryPrivacy.PRIVATE,
        )

    def test_owner_can_see_private_photos(self):
        private_photo = self.make_photo(
            owner=self.personal,
            album=self.album,
            privacy=GalleryPrivacy.PRIVATE,
        )

        photos = get_album_photos(
            owner=self.personal,
            album_id=self.album.pk,
            viewer=self.personal,
        )

        self.assertIn(private_photo, photos)

    def test_other_account_only_sees_public_photos(self):
        public_photo = self.make_photo(
            owner=self.personal,
            album=self.album,
            privacy=GalleryPrivacy.PUBLIC,
        )

        private_photo = self.make_photo(
            owner=self.personal,
            album=self.album,
            privacy=GalleryPrivacy.PRIVATE,
        )

        photos = get_album_photos(
            owner=self.personal,
            album_id=self.album.pk,
            viewer=self.institution,
        )

        self.assertIn(public_photo, photos)
        self.assertNotIn(private_photo, photos)

    def test_other_account_cannot_view_private_album(self):
        self.album.privacy = GalleryPrivacy.PRIVATE
        self.album.save()

        with self.assertRaises(PermissionDenied):
            get_album_photos(
                owner=self.personal,
                album_id=self.album.pk,
                viewer=self.institution,
            )

    def test_other_account_cannot_update_album(self):
        with self.assertRaises(
            (PermissionDenied, GalleryAlbum.DoesNotExist)
        ):
            update_album(
                owner=self.institution,
                album_id=self.album.pk,
                name="Unauthorized Update",
            )

        self.album.refresh_from_db()

        self.assertEqual(
            self.album.name,
            "My Photos",
        )

    def test_personal_and_institution_photos_are_separate(self):
        personal_photo = self.make_photo(
            owner=self.personal,
            caption="Personal Photo",
        )

        institution_photo = self.make_photo(
            owner=self.institution,
            caption="Institution Photo",
        )

        personal_photos = GalleryMedia.objects.filter(
            owner=self.personal,
        )

        institution_photos = GalleryMedia.objects.filter(
            owner=self.institution,
        )

        self.assertIn(personal_photo, personal_photos)
        self.assertNotIn(institution_photo, personal_photos)

        self.assertIn(institution_photo, institution_photos)
        self.assertNotIn(personal_photo, institution_photos)


    def test_upload_photo_service(self):
        photo = upload_photo(
            owner=self.personal,
            uploaded_file=self.make_image(),
            caption="Gallery photo",
        )

        self.assertEqual(photo.owner, self.personal)
        self.assertEqual(photo.caption, "Gallery photo")
        self.assertEqual(
            photo.privacy,
            GalleryPrivacy.PUBLIC,
        )
        self.assertTrue(photo.file.name)
        self.assertTrue(
            photo.file.storage.exists(photo.file.name)
        )

    def test_upload_photo_to_own_album(self):
        album = create_album(
            owner=self.personal,
            name="My Album",
        )

        photo = upload_photo(
            owner=self.personal,
            uploaded_file=self.make_image(),
            album_id=album.id,
        )

        self.assertEqual(photo.album, album)

    def test_upload_photo_rejects_other_account_album(self):
        album = create_album(
            owner=self.institution,
            name="Institution Album",
        )

        with self.assertRaises(GalleryAlbum.DoesNotExist):
            upload_photo(
                owner=self.personal,
                uploaded_file=self.make_image(),
                album_id=album.id,
            )

    def test_upload_private_photo(self):
        photo = upload_photo(
            owner=self.personal,
            uploaded_file=self.make_image(),
            privacy=GalleryPrivacy.PRIVATE,
        )

        self.assertEqual(
            photo.privacy,
            GalleryPrivacy.PRIVATE,
        )

    def test_update_photo_service(self):
        photo = upload_photo(
            owner=self.personal,
            uploaded_file=self.make_image(),
        )

        updated = update_photo(
            owner=self.personal,
            photo_id=photo.id,
            caption="Updated caption",
            privacy=GalleryPrivacy.PRIVATE,
        )

        updated.refresh_from_db()

        self.assertEqual(
            updated.caption,
            "Updated caption",
        )
        self.assertEqual(
            updated.privacy,
            GalleryPrivacy.PRIVATE,
        )

    def test_other_account_cannot_update_photo(self):
        photo = upload_photo(
            owner=self.personal,
            uploaded_file=self.make_image(),
        )

        with self.assertRaises(GalleryMedia.DoesNotExist):
            update_photo(
                owner=self.institution,
                photo_id=photo.id,
                caption="Unauthorized",
            )

        photo.refresh_from_db()

        self.assertNotEqual(
            photo.caption,
            "Unauthorized",
        )


class GalleryAPITests(TestCase):

    def setUp(self):
        from rest_framework_simplejwt.tokens import AccessToken

        self.personal_identity = UserIdentity.objects.create(
            username="gallery_api_personal",
            email="gallery_api_personal@example.com",
        )

        self.institution_identity = UserIdentity.objects.create(
            username="gallery_api_institution",
            email="gallery_api_institution@example.com",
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

        self.auth = {
            "HTTP_AUTHORIZATION": (
                f"Bearer {AccessToken.for_user(self.personal_identity)}"
            )
        }

        self.institution_auth = {
            "HTTP_AUTHORIZATION": (
                f"Bearer {AccessToken.for_user(self.institution_identity)}"
            )
        }

        self.public_album = GalleryAlbum.objects.create(
            owner=self.personal,
            name="Public Album",
            privacy=GalleryPrivacy.PUBLIC,
        )

        self.private_album = GalleryAlbum.objects.create(
            owner=self.personal,
            name="Private Album",
            privacy=GalleryPrivacy.PRIVATE,
        )

    def make_image(self):
        buffer = BytesIO()
        Image.new("RGB", (1200, 800), "blue").save(
            buffer, format="JPEG"
        )
        return SimpleUploadedFile(
            "test.jpg",
            buffer.getvalue(),
            content_type="image/jpeg",
        )

    def account_url(self):
        return (
            f"/api/gallery/accounts/"
            f"{self.personal.account_type}/{self.personal.id}/"
        )

    def album_url(self, album):
        return f"{self.account_url()}albums/{album.id}/photos/"

    def test_anonymous_gallery_rejected(self):
        response = self.client.get("/api/gallery/")
        self.assertEqual(response.status_code, 401)

    def test_authenticated_gallery(self):
        response = self.client.get(
            "/api/gallery/",
            **self.auth,
        )
        self.assertEqual(response.status_code, 200)

    def test_create_album(self):
        response = self.client.post(
            "/api/gallery/albums/",
            data=json.dumps({
                "name": "New Album",
                "privacy": "private",
            }),
            content_type="application/json",
            **self.auth,
        )
        self.assertEqual(response.status_code, 201)

        self.assertTrue(
            GalleryAlbum.objects.filter(
                owner=self.personal,
                name="New Album",
                privacy="private",
            ).exists()
        )

    def test_invalid_json_object(self):
        response = self.client.post(
            "/api/gallery/albums/",
            data="[]",
            content_type="application/json",
            **self.auth,
        )
        self.assertEqual(response.status_code, 400)

    def test_invalid_image_rejected(self):
        response = self.client.post(
            "/api/gallery/photos/",
            data={
                "file": SimpleUploadedFile(
                    "invalid.jpg",
                    b"invalid image",
                    content_type="image/jpeg",
                )
            },
            **self.auth,
        )
        self.assertEqual(response.status_code, 400)

    def test_public_gallery_hides_private_album(self):
        response = self.client.get(
            self.account_url(),
            **self.institution_auth,
        )
        self.assertEqual(response.status_code, 200)

        ids = {
            album["id"]
            for album in response.json()["albums"]
        }

        self.assertIn(self.public_album.id, ids)
        self.assertNotIn(self.private_album.id, ids)

    def test_other_account_can_view_public_album(self):
        response = self.client.get(
            self.album_url(self.public_album),
            **self.institution_auth,
        )
        self.assertEqual(response.status_code, 200)

    def test_other_account_cannot_view_private_album(self):
        response = self.client.get(
            self.album_url(self.private_album),
            **self.institution_auth,
        )
        self.assertEqual(response.status_code, 403)

    def test_owner_can_view_private_album(self):
        response = self.client.get(
            f"/api/gallery/albums/{self.private_album.id}/photos/",
            **self.auth,
        )
        self.assertEqual(response.status_code, 200)

    def test_upload_and_read_protected_photo(self):
        with TemporaryDirectory() as tmp:
            storage = FileSystemStorage(location=tmp)
            field = GalleryMedia._meta.get_field("file")

            with patch.object(field, "storage", storage):
                response = self.client.post(
                    "/api/gallery/photos/",
                    data={
                        "file": self.make_image(),
                        "caption": "Gallery Test",
                    },
                    **self.auth,
                )

                self.assertEqual(response.status_code, 201)

                photo_id = response.json()["id"]

                response = self.client.get(
                    f"/api/gallery/photos/{photo_id}/file/",
                    **self.auth,
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response["Cache-Control"],
                    "private, no-store",
                )
                self.assertTrue(
                    b"".join(response.streaming_content)
                )
                response.close()

    def test_private_photo_file_hidden_from_other_account(self):
        with TemporaryDirectory() as tmp:
            storage = FileSystemStorage(location=tmp)
            field = GalleryMedia._meta.get_field("file")

            with patch.object(field, "storage", storage):
                response = self.client.post(
                    "/api/gallery/photos/",
                    data={
                        "file": self.make_image(),
                        "privacy": "private",
                    },
                    **self.auth,
                )

                self.assertEqual(response.status_code, 201)
                photo_id = response.json()["id"]

                response = self.client.get(
                    f"/api/gallery/photos/{photo_id}/file/",
                    **self.institution_auth,
                        )

                status = response.status_code
                response.close()
                self.assertEqual(status, 404)

    def test_public_photo_inside_private_album_is_hidden(self):
        with TemporaryDirectory() as tmp:
            storage = FileSystemStorage(location=tmp)
            field = GalleryMedia._meta.get_field("file")

            with patch.object(field, "storage", storage):
                response = self.client.post(
                    "/api/gallery/photos/",
                    data={
                        "file": self.make_image(),
                        "album_id": self.private_album.id,
                        "privacy": "public",
                    },
                    **self.auth,
                )

                self.assertEqual(response.status_code, 201)
                photo_id = response.json()["id"]

                response = self.client.get(
                    f"/api/gallery/photos/{photo_id}/file/",
                    **self.institution_auth,
                        )

                status = response.status_code
                response.close()
                self.assertEqual(status, 404)

    def test_other_account_cannot_update_album(self):
        response = self.client.patch(
            f"/api/gallery/albums/{self.public_album.id}/",
            data=json.dumps({"name": "Hacked"}),
            content_type="application/json",
            **self.institution_auth,
        )
        self.assertEqual(response.status_code, 404)

    def test_owner_can_delete_album(self):
        response = self.client.delete(
            f"/api/gallery/albums/{self.public_album.id}/delete/",
            **self.auth,
        )

        self.assertEqual(response.status_code, 204)
        self.assertFalse(
            GalleryAlbum.objects.filter(
                id=self.public_album.id
            ).exists()
        )

    def test_other_account_cannot_delete_album(self):
        response = self.client.delete(
            f"/api/gallery/albums/{self.public_album.id}/delete/",
            **self.institution_auth,
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            GalleryAlbum.objects.filter(
                id=self.public_album.id
            ).exists()
        )

    def test_delete_photo_removes_protected_file(self):
        with TemporaryDirectory() as tmp:
            storage = FileSystemStorage(location=tmp)
            field = GalleryMedia._meta.get_field("file")

            with patch.object(field, "storage", storage):
                response = self.client.post(
                    "/api/gallery/photos/",
                    data={"file": self.make_image()},
                    **self.auth,
                )

                self.assertEqual(response.status_code, 201)

                photo = GalleryMedia.objects.get(
                    id=response.json()["id"]
                )
                photo_id = photo.id
                file_name = photo.file.name

                self.assertTrue(storage.exists(file_name))

                with self.captureOnCommitCallbacks(execute=True):
                    response = self.client.delete(
                        f"/api/gallery/photos/{photo_id}/delete/",
                        **self.auth,
                    )

                self.assertEqual(response.status_code, 204)
                self.assertFalse(storage.exists(file_name))
                self.assertFalse(
                    GalleryMedia.objects.filter(
                        id=photo_id
                    ).exists()
                )

    def test_other_account_cannot_delete_photo(self):
        with TemporaryDirectory() as tmp:
            storage = FileSystemStorage(location=tmp)
            field = GalleryMedia._meta.get_field("file")

            with patch.object(field, "storage", storage):
                response = self.client.post(
                    "/api/gallery/photos/",
                    data={"file": self.make_image()},
                    **self.auth,
                )

                self.assertEqual(response.status_code, 201)
                photo_id = response.json()["id"]

                response = self.client.delete(
                    f"/api/gallery/photos/{photo_id}/delete/",
                    **self.institution_auth,
                )

                self.assertEqual(response.status_code, 404)
                self.assertTrue(
                    GalleryMedia.objects.filter(
                        id=photo_id
                    ).exists()
                )

    def test_delete_album_removes_photos_and_files(self):
        with TemporaryDirectory() as tmp:
            storage = FileSystemStorage(location=tmp)
            field = GalleryMedia._meta.get_field("file")

            with patch.object(field, "storage", storage):
                file_names = []

                for i in range(2):
                    response = self.client.post(
                        "/api/gallery/photos/",
                        data={
                            "file": self.make_image(),
                            "album_id": self.public_album.id,
                        },
                        **self.auth,
                    )

                    self.assertEqual(response.status_code, 201)

                    photo = GalleryMedia.objects.get(
                        id=response.json()["id"]
                    )
                    file_names.append(photo.file.name)

                with self.captureOnCommitCallbacks(execute=True):
                    response = self.client.delete(
                        f"/api/gallery/albums/{self.public_album.id}/delete/",
                        **self.auth,
                    )

                self.assertEqual(response.status_code, 204)

                self.assertFalse(
                    GalleryMedia.objects.filter(
                        album_id=self.public_album.id
                    ).exists()
                )

                for file_name in file_names:
                    self.assertFalse(
                        storage.exists(file_name)
                    )


class GalleryProfileMappingTests(TestCase):

    def setUp(self):
        from rest_framework_simplejwt.tokens import AccessToken
        from identity.models import PersonalAccount
        from institution.models import (
            InstitutionProfile,
            InstitutionType,
            InstitutionTypeGroup,
        )

        self.personal_identity = UserIdentity.objects.create(
            username="gallery_mapping_personal",
            email="gallery_mapping_personal@example.com",
        )

        self.institution_identity = UserIdentity.objects.create(
            username="gallery_mapping_institution",
            email="gallery_mapping_institution@example.com",
        )

        self.personal, _ = AccountType.objects.get_or_create(
            identity=self.personal_identity,
            account_type=AccountType.Type.PERSONAL,
            defaults={"is_primary": True},
        )

        self.institution, _ = AccountType.objects.get_or_create(
            identity=self.institution_identity,
            account_type=AccountType.Type.INSTITUTION,
            defaults={"is_primary": True},
        )

        self.personal_profile, _ = (
            PersonalAccount.objects.get_or_create(
                identity=self.personal_identity,
            )
        )

        country_model = (
            InstitutionProfile._meta
            .get_field("country")
            .remote_field.model
        )

        region_model = (
            country_model._meta
            .get_field("region")
            .remote_field.model
        )

        region = region_model.objects.create(
            name="Gallery Test Region"
        )

        country = country_model.objects.create(
            region=region,
            name="Gallery Test Country",
            code="GLT",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Gallery Test Group"
        )

        institution_type = InstitutionType.objects.create(
            group=group,
            name="Gallery Test Institution Type",
        )

        self.institution_profile, _ = (
            InstitutionProfile.objects.get_or_create(
                identity=self.institution_identity,
                defaults={
                    "institution_name": "Gallery Test Institution",
                    "institution_type": institution_type,
                    "country": country,
                },
            )
        )

        self.auth = {
            "HTTP_AUTHORIZATION": (
                f"Bearer {AccessToken.for_user(self.personal_identity)}"
            )
        }

    def profile_url(self, account_type, profile_id):
        return (
            f"/api/gallery/profiles/"
            f"{account_type}/{profile_id}/"
        )

    def test_personal_profile_mapping(self):
        response = self.client.get(
            self.profile_url(
                "personal",
                self.personal_profile.id,
            ),
            **self.auth,
        )

        self.assertEqual(response.status_code, 200)

    def test_institution_profile_mapping(self):
        response = self.client.get(
            self.profile_url(
                "institution",
                self.institution_profile.id,
            ),
            **self.auth,
        )

        self.assertEqual(response.status_code, 200)

    def test_personal_profile_uuid_mapping(self):
        response = self.client.get(
            self.profile_url(
                "personal",
                self.personal_identity.user_id,
            ),
            **self.auth,
        )

        self.assertEqual(response.status_code, 200)

    def test_institution_profile_uuid_mapping(self):
        response = self.client.get(
            self.profile_url(
                "institution",
                self.institution_identity.user_id,
            ),
            **self.auth,
        )

        self.assertEqual(response.status_code, 200)

    def test_invalid_profile_rejected(self):
        response = self.client.get(
            self.profile_url("personal", 999999),
            **self.auth,
        )

        self.assertEqual(response.status_code, 404)

    def test_unsupported_account_type_rejected(self):
        response = self.client.get(
            self.profile_url(
                "company",
                self.personal_profile.id,
            ),
            **self.auth,
        )

        self.assertEqual(response.status_code, 404)

    def test_inactive_account_rejected(self):
        self.institution.is_active = False
        self.institution.save()

        response = self.client.get(
            self.profile_url(
                "institution",
                self.institution_profile.id,
            ),
            **self.auth,
        )

        self.assertEqual(response.status_code, 404)

    def test_inactive_institution_profile_rejected(self):
        self.institution_profile.is_active = False
        self.institution_profile.save()

        response = self.client.get(
            self.profile_url(
                "institution",
                self.institution_profile.id,
            ),
            **self.auth,
        )

        self.assertEqual(response.status_code, 404)

    def test_other_profile_private_album_hidden(self):
        GalleryAlbum.objects.create(
            owner=self.institution,
            name="Public Mapping Album",
            privacy=GalleryPrivacy.PUBLIC,
        )

        GalleryAlbum.objects.create(
            owner=self.institution,
            name="Private Mapping Album",
            privacy=GalleryPrivacy.PRIVATE,
        )

        response = self.client.get(
            self.profile_url(
                "institution",
                self.institution_profile.id,
            ),
            **self.auth,
        )

        self.assertEqual(response.status_code, 200)

        names = [
            album["name"]
            for album in response.json()["albums"]
        ]

        self.assertIn("Public Mapping Album", names)
        self.assertNotIn("Private Mapping Album", names)

    def test_anonymous_profile_gallery_rejected(self):
        response = self.client.get(
            self.profile_url(
                "personal",
                self.personal_profile.id,
            ),
        )

        self.assertEqual(response.status_code, 401)
