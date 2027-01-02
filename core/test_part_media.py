from django.test import TestCase
from django.urls import reverse

from activity.models import ActivityPart
from activity.tests import (
    ActivityCentralEngineAPITests,
    ActivityPartAPITests,
)
from blogs.models import BlogPart
from blogs.tests import BlogAPITests, BlogPartAPITests
from gallery.models import GalleryAlbum, GalleryMedia
from identity.models import AccountType


class PartMediaTestMixin:

    def workspace(self, identity):
        return AccountType.objects.get(
            identity=identity,
            is_active=True,
        )

    def photo(
        self,
        workspace,
        privacy="public",
        album=None,
    ):
        return GalleryMedia.objects.create(
            owner=workspace,
            album=album,
            privacy=privacy,
            file="gallery/test-image.jpg",
        )

    def assert_status(self, response, status):
        self.assertEqual(
            response.status_code,
            status,
            response.content,
        )

    def test_attach_multiple_images(self):
        parent = self.make_parent()
        workspace = self.owner_workspace()

        first = self.photo(workspace)
        second = self.photo(workspace)

        response = self.post_media(
            parent,
            media_ids=[second.id, first.id],
        )

        self.assert_status(response, 201)

        self.assertEqual(
            response.json()["media_ids"],
            [second.id, first.id],
        )

    def test_reorder_images(self):
        parent = self.make_parent()
        workspace = self.owner_workspace()

        first = self.photo(workspace)
        second = self.photo(workspace)

        response = self.post_media(
            parent,
            media_ids=[first.id, second.id],
        )

        self.assert_status(response, 201)

        response = self.patch_media(
            parent,
            response.json()["id"],
            media_ids=[second.id, first.id],
        )

        self.assert_status(response, 200)

        self.assertEqual(
            response.json()["media_ids"],
            [second.id, first.id],
        )

    def test_duplicate_image_rejected(self):
        parent = self.make_parent()
        photo = self.photo(self.owner_workspace())

        response = self.post_media(
            parent,
            media_ids=[photo.id, photo.id],
        )

        self.assert_status(response, 400)

        self.assertFalse(
            self.part_model.objects.filter(
                media_links__media=photo,
            ).exists()
        )

    def test_foreign_image_rejected(self):
        parent = self.make_parent()
        photo = self.photo(self.other_workspace())

        response = self.post_media(
            parent,
            media_ids=[photo.id],
        )

        self.assert_status(response, 400)

    def test_private_image_rejected(self):
        parent = self.make_parent()

        photo = self.photo(
            self.owner_workspace(),
            privacy="private",
        )

        response = self.post_media(
            parent,
            media_ids=[photo.id],
        )

        self.assert_status(response, 400)

    def test_private_album_image_rejected(self):
        parent = self.make_parent()
        workspace = self.owner_workspace()

        album = GalleryAlbum.objects.create(
            owner=workspace,
            name="Private Test Album",
            privacy="private",
        )

        photo = self.photo(
            workspace,
            privacy="public",
            album=album,
        )

        response = self.post_media(
            parent,
            media_ids=[photo.id],
        )

        self.assert_status(response, 400)

    def test_remove_media_preserves_gallery(self):
        parent = self.make_parent()
        photo = self.photo(self.owner_workspace())

        response = self.post_media(
            parent,
            media_ids=[photo.id],
        )

        self.assert_status(response, 201)

        part_id = response.json()["id"]

        response = self.patch_media(
            parent,
            part_id,
            media_ids=[],
        )

        self.assert_status(response, 200)

        self.assertEqual(
            response.json()["media_ids"],
            [],
        )

        self.assertTrue(
            GalleryMedia.objects.filter(
                id=photo.id,
            ).exists()
        )

        self.assertFalse(
            self.part_model.objects.filter(
                id=part_id,
                media_links__media=photo,
            ).exists()
        )

    def test_edit_content_preserves_media(self):
        parent = self.make_parent()
        photo = self.photo(self.owner_workspace())

        response = self.post_media(
            parent,
            media_ids=[photo.id],
        )

        self.assert_status(response, 201)

        response = self.patch_media(
            parent,
            response.json()["id"],
            title="Updated Part",
        )

        self.assert_status(response, 200)

        self.assertEqual(
            response.json()["media_ids"],
            [photo.id],
        )

    def test_changed_gallery_privacy_hides_media(self):
        parent = self.make_parent()
        photo = self.photo(self.owner_workspace())

        response = self.post_media(
            parent,
            media_ids=[photo.id],
            status="published",
        )

        self.assert_status(response, 201)

        part_id = response.json()["id"]

        photo.privacy = "private"
        photo.save(update_fields=["privacy"])

        response = self.patch_media(
            parent,
            part_id,
            title="Privacy Updated",
        )

        self.assert_status(response, 200)

        self.assertEqual(
            response.json()["media_ids"],
            [],
        )

        self.assertTrue(
            GalleryMedia.objects.filter(
                id=photo.id,
            ).exists()
        )


class BlogPartMediaTests(
    PartMediaTestMixin,
    TestCase,
):

    BASE_URL = BlogAPITests.BASE_URL

    setUp = BlogAPITests.setUp
    create_personal = BlogAPITests.create_personal
    auth = BlogAPITests.auth
    post_blog = BlogAPITests.post_blog
    create_blog = BlogAPITests.create_blog

    parts_url = BlogPartAPITests.parts_url
    part_url = BlogPartAPITests.part_url
    post_part = BlogPartAPITests.post_part
    patch_part = BlogPartAPITests.patch_part

    part_model = BlogPart

    def make_parent(self):
        return self.create_blog()

    def owner_workspace(self):
        return self.workspace(self.identity)

    def other_workspace(self):
        return self.workspace(self.other_identity)

    def post_media(self, parent, **data):
        return self.post_part(parent, {
            "title": "Media Part",
            "content": "Media Part Content",
            **data,
        })

    def patch_media(self, parent, part_id, **data):
        return self.patch_part(
            parent,
            self.part_model.objects.get(id=part_id),
            data,
        )


class ActivityPartMediaTests(
    PartMediaTestMixin,
    TestCase,
):

    setUp = ActivityCentralEngineAPITests.setUp
    auth_headers = (
        ActivityCentralEngineAPITests.auth_headers
    )
    create_activity = (
        ActivityCentralEngineAPITests.create_activity
    )

    create_part = ActivityPartAPITests.create_part
    update_part = ActivityPartAPITests.update_part

    part_model = ActivityPart

    def make_parent(self):
        return self.create_activity(
            AccountType.Type.PERSONAL,
        )["id"]

    def owner_workspace(self):
        return self.workspace(
            self.accounts[
                AccountType.Type.PERSONAL
            ]["identity"]
        )

    def other_workspace(self):
        return self.workspace(
            self.accounts[
                AccountType.Type.INSTITUTION
            ]["identity"]
        )

    def post_media(self, parent, **data):
        return self.create_part(
            parent,
            AccountType.Type.PERSONAL,
            **data,
        )

    def patch_media(self, parent, part_id, **data):
        return self.update_part(
            parent,
            part_id,
            AccountType.Type.PERSONAL,
            **data,
        )

    def test_published_part_media_in_feed(self):
        activity_id = self.make_parent()
        workspace = self.owner_workspace()

        published_photo = self.photo(workspace)
        draft_photo = self.photo(workspace)

        published = self.post_media(
            activity_id,
            status="published",
            media_ids=[published_photo.id],
        )

        draft = self.post_media(
            activity_id,
            status="draft",
            media_ids=[draft_photo.id],
        )

        self.assert_status(published, 201)
        self.assert_status(draft, 201)

        response = self.client.get(
            reverse("activity-feed"),
            **self.auth_headers(
                AccountType.Type.PERSONAL,
            ),
        )

        self.assert_status(response, 200)

        activity = next(
            item
            for item in response.json()["results"]
            if item["id"] == activity_id
        )

        self.assertEqual(
            len(activity["parts"]),
            1,
        )

        self.assertEqual(
            activity["parts"][0]["media_ids"],
            [published_photo.id],
        )
