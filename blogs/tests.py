import json

from django.contrib.contenttypes.models import ContentType
from django.test import TestCase

from rest_framework_simplejwt.tokens import RefreshToken

from activity.models import Activity
from blogs.models import Blog, BlogMedia, BlogPart
from gallery.models import GalleryMedia
from companies.models import Country, Region
from identity.models import AccountType, PersonalAccount, UserIdentity
from institution.models import (
    InstitutionProfile,
    InstitutionType,
    InstitutionTypeGroup,
)


class BlogAPITests(TestCase):

    BASE_URL = "/api/blogs/"

    def setUp(self):
        region = Region.objects.create(
            name="Blog Test Region",
        )

        self.country = Country.objects.create(
            region=region,
            name="Blog Test Country",
            code="BTC",
        )

        self.other_country = Country.objects.create(
            region=region,
            name="Other Test Country",
            code="OTC",
        )

        self.identity, self.account = self.create_personal(
            "blog_author"
        )

        self.other_identity, self.other_account = self.create_personal(
            "blog_reader"
        )

        self.account.present_country = self.country
        self.account.save(update_fields=["present_country"])

        self.other_account.present_country = self.other_country
        self.other_account.save(update_fields=["present_country"])

        self.institution_identity = UserIdentity.objects.create(
            email="blog-institution@example.com",
            username="blog_institution",
            status=UserIdentity.Status.ACTIVE,
        )

        AccountType.objects.create(
            identity=self.institution_identity,
            account_type=AccountType.Type.INSTITUTION,
            is_primary=True,
            is_active=True,
        )

        group = InstitutionTypeGroup.objects.create(
            name="Blog Test Group",
        )

        institution_type = InstitutionType.objects.create(
            group=group,
            name="Blog Test Institution Type",
        )

        self.institution = InstitutionProfile.objects.create(
            identity=self.institution_identity,
            institution_name="Blog Test Institution",
            institution_type=institution_type,
            country=self.country,
        )

    def create_personal(self, username):
        identity = UserIdentity.objects.create(
            email=f"{username}@example.com",
            username=username,
            status=UserIdentity.Status.ACTIVE,
        )

        AccountType.objects.create(
            identity=identity,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )

        account = PersonalAccount.objects.create(
            identity=identity,
            display_name=username,
            username=username,
        )

        return identity, account

    def auth(self, identity):
        token = RefreshToken.for_user(identity).access_token

        return {
            "HTTP_AUTHORIZATION": f"Bearer {token}",
        }

    def post_blog(self, data, identity=None):
        return self.client.post(
            self.BASE_URL,
            data=json.dumps(data),
            content_type="application/json",
            **self.auth(identity or self.identity),
        )

    def patch_blog(self, blog_id, data, identity=None):
        return self.client.patch(
            f"{self.BASE_URL}{blog_id}/",
            data=json.dumps(data),
            content_type="application/json",
            **self.auth(identity or self.identity),
        )

    def get_blog(self, blog_id, identity=None):
        return self.client.get(
            f"{self.BASE_URL}{blog_id}/",
            **self.auth(identity or self.identity),
        )

    def delete_blog(self, blog_id, identity=None):
        return self.client.delete(
            f"{self.BASE_URL}{blog_id}/",
            **self.auth(identity or self.identity),
        )

    def share_blog(
        self,
        blog,
        identity=None,
        data=None,
        expected=201,
    ):
        response = self.client.post(
            f"{self.BASE_URL}{blog.id}/share/",
            data=json.dumps({} if data is None else data),
            content_type="application/json",
            **self.auth(identity or self.identity),
        )

        self.assertEqual(
            response.status_code,
            expected,
            response.content,
        )

        return response

    def create_blog(
        self,
        title="Test Blog",
        visibility="public",
        published=True,
        country_id=None,
    ):
        data = {
            "title": title,
            "content": "Test Blog Content",
            "visibility": visibility,
            "is_published": published,
        }

        if country_id is not None:
            data["country_id"] = country_id

        response = self.post_blog(data)

        self.assertEqual(
            response.status_code,
            201,
            response.content,
        )

        return Blog.objects.get(id=response.json()["id"])

    # 1. Public Blog and Activity

    def test_public_blog_requires_explicit_activity_share(self):
        blog = self.create_blog()

        self.assertIsNone(blog.activity_id)

        self.share_blog(blog)

        blog.refresh_from_db()
        self.assertIsNotNone(blog.activity_id)

        activity = blog.activity

        self.assertEqual(activity.activity_type, "blog")
        self.assertEqual(activity.category, "personal")
        self.assertEqual(activity.content, blog.title)
        self.assertTrue(activity.is_published)

        self.assertEqual(
            activity.personal_account,
            self.account,
        )

        self.assertEqual(
            activity.created_by,
            self.identity,
        )

        self.assertEqual(
            activity.publisher_content_type,
            ContentType.objects.get_for_model(self.account),
        )

        self.assertEqual(
            activity.publisher_object_id,
            str(self.account.pk),
        )

        response = self.get_blog(
            blog.id,
            self.other_identity,
        )

        self.assertEqual(response.status_code, 200)

    def test_draft_blog_can_be_shared_independently(self):
        blog = self.create_blog(published=False)

        self.assertIsNone(blog.activity_id)

        response = self.share_blog(blog)

        blog.refresh_from_db()

        self.assertEqual(
            response.json()["id"],
            blog.activity_id,
        )

        self.assertFalse(blog.is_published)
        self.assertTrue(blog.activity.is_published)

        reader = self.get_blog(
            blog.id,
            self.other_identity,
        )

        self.assertEqual(reader.status_code, 404)

    def test_repeated_share_reuses_existing_activity(self):
        blog = self.create_blog()

        first = self.share_blog(blog)

        activity_id = first.json()["id"]

        second = self.share_blog(
            blog,
            expected=200,
        )

        blog.refresh_from_db()

        self.assertEqual(
            second.json()["id"],
            activity_id,
        )

        self.assertEqual(
            blog.activity_id,
            activity_id,
        )

        self.assertEqual(
            Activity.objects.filter(
                personal_account=self.account,
                activity_type="blog",
            ).count(),
            1,
        )

    # 2. Draft Blog

    def test_draft_blog_does_not_create_activity(self):
        blog = self.create_blog(published=False)

        self.assertIsNone(blog.activity_id)

        owner_response = self.get_blog(blog.id)

        self.assertEqual(owner_response.status_code, 200)

        other_response = self.get_blog(
            blog.id,
            self.other_identity,
        )

        self.assertEqual(other_response.status_code, 404)

    # 3. Only Me Blog

    def test_only_me_blog_is_private(self):
        blog = self.create_blog(
            visibility="only_me",
        )

        self.assertIsNone(blog.activity_id)

        owner_response = self.get_blog(blog.id)

        self.assertEqual(owner_response.status_code, 200)

        other_response = self.get_blog(
            blog.id,
            self.other_identity,
        )

        self.assertEqual(other_response.status_code, 404)

    # 4. Local Blog

    def test_local_blog_country_visibility(self):
        blog = self.create_blog(
            visibility="local",
            country_id=self.country.id,
        )

        self.assertIsNone(blog.activity_id)

        response = self.get_blog(
            blog.id,
            self.other_identity,
        )

        self.assertEqual(response.status_code, 404)

        self.other_account.present_country = self.country
        self.other_account.save(
            update_fields=["present_country"]
        )

        response = self.get_blog(
            blog.id,
            self.other_identity,
        )

        self.assertEqual(response.status_code, 200)

    # 5. Update Activity

    def test_blog_update_updates_activity(self):
        blog = self.create_blog()
        self.share_blog(blog)
        blog.refresh_from_db()

        activity_id = blog.activity_id

        response = self.patch_blog(
            blog.id,
            {"title": "Updated Blog Title"},
        )

        self.assertEqual(
            response.status_code,
            200,
            response.content,
        )

        blog.refresh_from_db()

        self.assertEqual(blog.activity_id, activity_id)

        blog.activity.refresh_from_db()

        self.assertEqual(
            blog.activity.content,
            "Updated Blog Title",
        )

    # 6. Duplicate Activity Prevention

    def test_blog_update_does_not_duplicate_activity(self):
        blog = self.create_blog()
        self.share_blog(blog)
        blog.refresh_from_db()

        activity_id = blog.activity_id

        for index in range(3):
            response = self.patch_blog(
                blog.id,
                {"title": f"Updated Title {index}"},
            )

            self.assertEqual(response.status_code, 200)

        blog.refresh_from_db()

        self.assertEqual(blog.activity_id, activity_id)

        self.assertEqual(
            Activity.objects.filter(
                id=activity_id,
            ).count(),
            1,
        )

        self.assertEqual(
            Blog.objects.filter(
                activity_id=activity_id,
            ).count(),
            1,
        )

    # 7. Visibility Change

    def test_visibility_change_preserves_activity_publishing(self):
        blog = self.create_blog()
        self.share_blog(blog)
        blog.refresh_from_db()

        activity_id = blog.activity_id

        response = self.patch_blog(
            blog.id,
            {"visibility": "only_me"},
        )

        self.assertEqual(response.status_code, 200)

        blog.refresh_from_db()

        self.assertEqual(blog.activity_id, activity_id)

        activity = Activity.objects.get(id=activity_id)

        self.assertTrue(activity.is_published)

        response = self.patch_blog(
            blog.id,
            {"visibility": "public"},
        )

        self.assertEqual(response.status_code, 200)

        blog.refresh_from_db()

        self.assertEqual(blog.activity_id, activity_id)

        activity.refresh_from_db()

        self.assertTrue(activity.is_published)

        self.assertEqual(
            Activity.objects.filter(id=activity_id).count(),
            1,
        )

    # 8. Republish

    def test_blog_publishing_is_independent_from_activity(self):
        blog = self.create_blog()
        self.share_blog(blog)
        blog.refresh_from_db()

        activity_id = blog.activity_id

        response = self.patch_blog(
            blog.id,
            {"is_published": False},
        )

        self.assertEqual(response.status_code, 200)

        blog.refresh_from_db()

        self.assertEqual(blog.activity_id, activity_id)

        activity = Activity.objects.get(id=activity_id)

        self.assertTrue(activity.is_published)

        response = self.patch_blog(
            blog.id,
            {"is_published": True},
        )

        self.assertEqual(response.status_code, 200)

        blog.refresh_from_db()

        self.assertEqual(blog.activity_id, activity_id)

        activity.refresh_from_db()

        self.assertTrue(activity.is_published)

        self.assertEqual(
            Activity.objects.filter(id=activity_id).count(),
            1,
        )

    # 9. Delete

    def test_delete_blog_deletes_activity(self):
        blog = self.create_blog()
        self.share_blog(blog)
        blog.refresh_from_db()

        blog_id = blog.id
        activity_id = blog.activity_id

        response = self.delete_blog(blog_id)

        self.assertEqual(
            response.status_code,
            200,
            response.content,
        )

        self.assertFalse(
            Blog.objects.filter(id=blog_id).exists()
        )

        self.assertFalse(
            Activity.objects.filter(id=activity_id).exists()
        )

    # 10. Validation

    def test_invalid_blog_data_is_rejected(self):
        invalid_data = [
            {
                "title": "",
                "content": "Test",
            },
            {
                "title": "Test",
                "content": "Test",
                "visibility": "invalid",
            },
            {
                "title": "Test",
                "content": "Test",
                "is_published": "true",
            },
            {
                "title": "Test",
                "content": "Test",
                "visibility": "local",
            },
        ]

        for data in invalid_data:
            response = self.post_blog(data)

            self.assertEqual(
                response.status_code,
                400,
                response.content,
            )

        self.assertEqual(Blog.objects.count(), 0)

        self.assertEqual(
            Activity.objects.filter(
                activity_type="blog",
            ).count(),
            0,
        )

    # 11. Ownership Protection

    def test_other_personal_account_cannot_edit_or_delete(self):
        blog = self.create_blog()
        self.share_blog(blog)
        blog.refresh_from_db()

        response = self.share_blog(
            blog,
            self.other_identity,
            expected=404,
        )

        self.assertEqual(response.status_code, 404)

        response = self.patch_blog(
            blog.id,
            {"title": "Unauthorized Update"},
            self.other_identity,
        )

        self.assertEqual(response.status_code, 404)

        response = self.delete_blog(
            blog.id,
            self.other_identity,
        )

        self.assertEqual(response.status_code, 404)

        blog.refresh_from_db()

        self.assertEqual(blog.title, "Test Blog")

        self.assertTrue(
            Activity.objects.filter(
                id=blog.activity_id,
            ).exists()
        )

    # 12. Institution Account Restriction

    def test_institution_can_create_blog(self):
        response = self.post_blog(
            {
                "title": "Institution Blog",
                "content": "Institution Content",
                "visibility": "public",
                "is_published": True,
            },
            self.institution_identity,
        )

        self.assertEqual(
            response.status_code,
            201,
            response.content,
        )

        self.assertEqual(Blog.objects.count(), 1)

        blog = Blog.objects.get()

        self.assertIsNone(blog.author)
        self.assertEqual(
            blog.owner_content_type.model,
            "institutionprofile",
        )
        self.assertEqual(
            blog.owner_object_id,
            self.institution.id,
        )
        self.assertEqual(blog.owner, self.institution)


    def test_institution_blog_list_uses_stable_user_id(self):
        public_response = self.post_blog({
            "title": "Institution Public Blog",
            "content": "Public content",
            "visibility": "public",
            "is_published": True,
        }, self.institution_identity)

        private_response = self.post_blog({
            "title": "Institution Private Blog",
            "content": "Private content",
            "visibility": "only_me",
            "is_published": False,
        }, self.institution_identity)

        self.assertEqual(public_response.status_code, 201, public_response.content)
        self.assertEqual(private_response.status_code, 201, private_response.content)

        response = self.client.get(
            f"{self.BASE_URL}?owner_user_id={self.institution_identity.user_id}&owner_account_type=institution",
            **self.auth(self.other_identity),
        )

        self.assertEqual(response.status_code, 200, response.content)

        titles = [blog["title"] for blog in response.json()["results"]]
        self.assertIn("Institution Public Blog", titles)
        self.assertNotIn("Institution Private Blog", titles)

    def test_institution_owner_filter_does_not_return_another_account_blog(self):
        self.create_blog(title="Personal Blog")

        response = self.client.get(
            f"{self.BASE_URL}?owner_user_id={self.institution_identity.user_id}&owner_account_type=institution",
            **self.auth(self.other_identity),
        )

        self.assertEqual(response.status_code, 200, response.content)

        titles = [blog["title"] for blog in response.json()["results"]]
        self.assertNotIn("Personal Blog", titles)

    def test_invalid_institution_owner_filter_is_rejected(self):
        response = self.client.get(
            f"{self.BASE_URL}?owner_user_id={self.institution_identity.user_id}&owner_account_type=company",
            **self.auth(self.other_identity),
        )

        self.assertEqual(response.status_code, 400, response.content)

    # Blog Media Tests

    def create_gallery_image(self, identity=None, privacy="public"):
        identity = identity or self.identity

        workspace = AccountType.objects.get(
            identity=identity,
            account_type=AccountType.Type.PERSONAL,
        )

        return GalleryMedia.objects.create(
            owner=workspace,
            file=f"test/blog_image_{identity.id}_{GalleryMedia.objects.count()}.jpg",
            privacy=privacy,
        )

    def test_create_blog_with_cover_image(self):
        image = self.create_gallery_image()

        response = self.post_blog({
            "title": "Cover Test",
            "content": "Test",
            "cover_image_id": image.id,
        })

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["cover_image_id"], image.id)

        blog = Blog.objects.get(id=response.json()["id"])
        self.assertEqual(blog.cover_image_id, image.id)

    def test_create_blog_with_multiple_images(self):
        first = self.create_gallery_image()
        second = self.create_gallery_image()
        third = self.create_gallery_image()

        image_ids = [first.id, second.id, third.id]

        response = self.post_blog({
            "title": "Multiple Images",
            "content": "Test",
            "media_ids": image_ids,
        })

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["media_ids"], image_ids)

        blog = Blog.objects.get(id=response.json()["id"])

        self.assertEqual(
            list(blog.media_items.values_list("media_id", flat=True)),
            image_ids,
        )

        self.assertEqual(
            list(blog.media_items.values_list("position", flat=True)),
            [0, 1, 2],
        )

    def test_reject_other_user_cover_image(self):
        image = self.create_gallery_image(self.other_identity)

        response = self.post_blog({
            "title": "Invalid Cover",
            "content": "Test",
            "cover_image_id": image.id,
        })

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Blog.objects.count(), 0)

    def test_reject_other_user_content_image(self):
        own_image = self.create_gallery_image()
        other_image = self.create_gallery_image(self.other_identity)

        response = self.post_blog({
            "title": "Invalid Media",
            "content": "Test",
            "media_ids": [own_image.id, other_image.id],
        })

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Blog.objects.count(), 0)
        self.assertEqual(BlogMedia.objects.count(), 0)

    def test_reject_duplicate_media(self):
        image = self.create_gallery_image()

        response = self.post_blog({
            "title": "Duplicate Media",
            "content": "Test",
            "media_ids": [image.id, image.id],
        })

        self.assertEqual(response.status_code, 400, response.content)

    def test_update_media_order(self):
        first = self.create_gallery_image()
        second = self.create_gallery_image()
        third = self.create_gallery_image()

        blog = self.create_blog()

        response = self.patch_blog(
            blog.id,
            {"media_ids": [third.id, first.id, second.id]},
        )

        self.assertEqual(response.status_code, 200, response.content)

        blog.refresh_from_db()

        self.assertEqual(
            list(blog.media_items.values_list("media_id", flat=True)),
            [third.id, first.id, second.id],
        )

    def test_remove_cover_and_all_content_images(self):
        cover = self.create_gallery_image()
        image = self.create_gallery_image()

        blog = self.create_blog()

        response = self.patch_blog(blog.id, {
            "cover_image_id": cover.id,
            "media_ids": [image.id],
        })

        self.assertEqual(response.status_code, 200, response.content)

        response = self.patch_blog(blog.id, {
            "cover_image_id": None,
            "media_ids": [],
        })

        self.assertEqual(response.status_code, 200, response.content)

        blog.refresh_from_db()

        self.assertIsNone(blog.cover_image_id)
        self.assertEqual(blog.media_items.count(), 0)

        self.assertTrue(
            GalleryMedia.objects.filter(id=cover.id).exists()
        )

        self.assertTrue(
            GalleryMedia.objects.filter(id=image.id).exists()
        )

    def test_title_update_preserves_existing_media(self):
        image = self.create_gallery_image()

        blog = self.create_blog()

        response = self.patch_blog(
            blog.id,
            {"media_ids": [image.id]},
        )

        self.assertEqual(response.status_code, 200, response.content)

        response = self.patch_blog(
            blog.id,
            {"title": "Updated Title"},
        )

        self.assertEqual(response.status_code, 200, response.content)

        self.assertEqual(
            response.json()["media_ids"],
            [image.id],
        )

    def test_unauthorized_user_cannot_modify_blog_media(self):
        image = self.create_gallery_image(self.other_identity)
        blog = self.create_blog()

        response = self.patch_blog(
            blog.id,
            {"media_ids": [image.id]},
            self.other_identity,
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(blog.media_items.count(), 0)

    def test_delete_blog_preserves_gallery_images(self):
        cover = self.create_gallery_image()
        image = self.create_gallery_image()

        blog = self.create_blog()

        response = self.patch_blog(blog.id, {
            "cover_image_id": cover.id,
            "media_ids": [image.id],
        })

        self.assertEqual(response.status_code, 200, response.content)

        response = self.delete_blog(blog.id)

        self.assertEqual(response.status_code, 200, response.content)

        self.assertEqual(BlogMedia.objects.count(), 0)

        self.assertTrue(
            GalleryMedia.objects.filter(id=cover.id).exists()
        )

        self.assertTrue(
            GalleryMedia.objects.filter(id=image.id).exists()
        )


class BlogPartAPITests(TestCase):

    BASE_URL = "/api/blogs/"

    setUp = BlogAPITests.setUp
    create_personal = BlogAPITests.create_personal
    auth = BlogAPITests.auth
    post_blog = BlogAPITests.post_blog
    create_blog = BlogAPITests.create_blog

    def parts_url(self, blog):
        return f"/api/blogs/{blog.id}/parts/"

    def part_url(self, blog, part):
        return f"{self.parts_url(blog)}{part.id}/"

    def post_part(self, blog, data, identity=None):
        return self.client.post(
            self.parts_url(blog),
            data=json.dumps(data),
            content_type="application/json",
            **self.auth(identity or self.identity),
        )

    def patch_part(self, blog, part, data, identity=None):
        return self.client.patch(
            self.part_url(blog, part),
            data=json.dumps(data),
            content_type="application/json",
            **self.auth(identity or self.identity),
        )

    def create_part(self, blog, title="Part 2", status="draft"):
        response = self.post_part(blog, {
            "title": title,
            "content": "Part content",
            "status": status,
        })

        self.assertEqual(
            response.status_code,
            201,
            response.content,
        )

        return BlogPart.objects.get(
            id=response.json()["id"],
        )

    def share_part(self, blog, part, data=None, identity=None):
        return self.client.post(
            f"{self.part_url(blog, part)}share/",
            data=json.dumps(data or {}),
            content_type="application/json",
            **self.auth(identity or self.identity),
        )

    def test_share_part_creates_standalone_activity(self):
        from activity.models import ActivityPart

        blog = self.create_blog()
        first = self.create_part(blog, "Selected Part")
        second = self.create_part(blog, "Private Part")

        before = Activity.objects.count()

        response = self.share_part(blog, first)

        self.assertEqual(
            response.status_code,
            201,
            response.content,
        )

        blog.refresh_from_db()
        first.refresh_from_db()

        activity = Activity.objects.get(
            id=response.json()["activity_id"],
        )

        shared = ActivityPart.objects.get(
            id=response.json()["activity_part_id"],
        )

        self.assertEqual(
            Activity.objects.count(),
            before + 1,
        )

        self.assertIsNone(blog.activity_id)
        self.assertEqual(activity.content, "")
        self.assertTrue(activity.is_published)

        self.assertEqual(shared.activity_id, activity.id)
        self.assertEqual(shared.blog_part_id, first.id)
        self.assertEqual(shared.title, first.title)
        self.assertEqual(shared.content, first.content)
        self.assertEqual(shared.status, "published")

        self.assertEqual(
            activity.parts.count(),
            1,
        )

        self.assertFalse(
            ActivityPart.objects.filter(
                blog_part=second,
            ).exists()
        )

        self.assertEqual(first.status, "draft")

    def test_repeated_part_share_reuses_activity(self):
        from activity.models import ActivityPart

        blog = self.create_blog()
        part = self.create_part(blog)

        first = self.share_part(blog, part)
        second = self.share_part(blog, part)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)

        self.assertEqual(
            first.json()["activity_id"],
            second.json()["activity_id"],
        )

        self.assertEqual(
            first.json()["activity_part_id"],
            second.json()["activity_part_id"],
        )

        self.assertEqual(
            ActivityPart.objects.filter(
                blog_part=part,
            ).count(),
            1,
        )

    def test_share_part_as_draft(self):
        from activity.models import ActivityPart

        blog = self.create_blog()
        part = self.create_part(blog)

        response = self.share_part(
            blog,
            part,
            {"status": "draft"},
        )

        self.assertEqual(response.status_code, 201)

        activity = Activity.objects.get(
            id=response.json()["activity_id"],
        )

        shared = ActivityPart.objects.get(
            id=response.json()["activity_part_id"],
        )

        self.assertFalse(activity.is_published)
        self.assertIsNone(activity.scheduled_at)
        self.assertEqual(shared.status, "draft")
        self.assertIsNone(shared.scheduled_at)

    def test_share_part_as_scheduled(self):
        from datetime import timedelta
        from django.utils import timezone
        from activity.models import ActivityPart

        blog = self.create_blog()
        part = self.create_part(blog)

        scheduled = (
            timezone.now() + timedelta(days=1)
        ).isoformat()

        response = self.share_part(
            blog,
            part,
            {
                "status": "scheduled",
                "scheduled_at": scheduled,
            },
        )

        self.assertEqual(
            response.status_code,
            201,
            response.content,
        )

        activity = Activity.objects.get(
            id=response.json()["activity_id"],
        )

        shared = ActivityPart.objects.get(
            id=response.json()["activity_part_id"],
        )

        self.assertFalse(activity.is_published)
        self.assertEqual(shared.status, "scheduled")

        self.assertEqual(
            activity.scheduled_at,
            shared.scheduled_at,
        )

    def test_other_user_cannot_share_blog_part(self):
        blog = self.create_blog()
        part = self.create_part(blog)

        other_identity, _ = self.create_personal(
            "part-sharing-other@example.com",
        )

        response = self.share_part(
            blog,
            part,
            identity=other_identity,
        )

        self.assertIn(
            response.status_code,
            [403, 404],
        )

        self.assertFalse(
            Activity.objects.filter(
                parts__blog_part=part,
            ).exists()
        )

    def test_part_share_preserves_blog_publishing(self):
        blog = self.create_blog()
        part = self.create_part(blog)

        original_status = blog.is_published
        original_schedule = blog.scheduled_at

        response = self.share_part(blog, part)

        self.assertEqual(response.status_code, 201)

        blog.refresh_from_db()

        self.assertEqual(
            blog.is_published,
            original_status,
        )

        self.assertEqual(
            blog.scheduled_at,
            original_schedule,
        )

        self.assertIsNone(blog.activity_id)

    def test_part_share_rejects_past_schedule(self):
        from datetime import timedelta
        from django.utils import timezone

        blog = self.create_blog()
        part = self.create_part(blog)

        past = (
            timezone.now() - timedelta(days=1)
        ).isoformat()

        before = Activity.objects.count()

        response = self.share_part(
            blog,
            part,
            {
                "status": "scheduled",
                "scheduled_at": past,
            },
        )

        self.assertEqual(response.status_code, 400)

        self.assertEqual(
            Activity.objects.count(),
            before,
        )

    def get_activity_feed_items(self):
        from django.urls import reverse

        response = self.client.get(
            reverse("activity-feed"),
            **self.auth(self.identity),
        )

        self.assertEqual(
            response.status_code,
            200,
            response.content,
        )

        payload = response.json()

        if isinstance(payload, list):
            return payload

        self.assertIn("results", payload)
        return payload["results"]

    def test_part_share_from_all_blog_visibilities(self):
        for visibility in ["public", "local", "only_me"]:
            with self.subTest(visibility=visibility):
                blog = self.create_blog(
                    title=f"Private Blog {visibility}",
                    visibility=visibility,
                    country_id=(
                        self.country.id
                        if visibility == "local"
                        else None
                    ),
                )

                part = self.create_part(
                    blog,
                    f"Selected {visibility}",
                )

                response = self.share_part(blog, part)

                self.assertEqual(
                    response.status_code,
                    201,
                    response.content,
                )

                blog.refresh_from_db()

                self.assertEqual(
                    blog.visibility,
                    visibility,
                )
                self.assertTrue(blog.is_published)
                self.assertIsNone(blog.activity_id)

                activity = Activity.objects.get(
                    id=response.json()["activity_id"],
                )

                self.assertTrue(activity.is_published)
                self.assertEqual(activity.content, "")

    def test_feed_contains_only_selected_blog_part(self):
        blog = self.create_blog(
            title="SECRET ORIGINAL BLOG TITLE",
            visibility="only_me",
        )

        selected = self.create_part(
            blog,
            "Visible Selected Part",
        )

        private = self.create_part(
            blog,
            "SECRET UNSHARED PART",
        )

        response = self.share_part(blog, selected)

        self.assertEqual(response.status_code, 201)

        activity_id = response.json()["activity_id"]

        items = self.get_activity_feed_items()

        matches = [
            item for item in items
            if item["id"] == activity_id
        ]

        self.assertEqual(len(matches), 1)

        item = matches[0]

        self.assertEqual(item["content"], "")
        self.assertEqual(len(item["parts"]), 1)

        shared = item["parts"][0]

        self.assertEqual(
            shared["title"],
            selected.title,
        )
        self.assertEqual(
            shared["content"],
            selected.content,
        )

        self.assertNotIn(
            private.title,
            json.dumps(item),
        )
        self.assertNotIn(
            blog.title,
            json.dumps(item),
        )

    def test_draft_and_scheduled_part_shares_not_in_feed(self):
        from datetime import timedelta
        from django.utils import timezone

        blog = self.create_blog()

        draft_part = self.create_part(
            blog,
            "Draft Activity Part",
        )

        scheduled_part = self.create_part(
            blog,
            "Scheduled Activity Part",
        )

        draft = self.share_part(
            blog,
            draft_part,
            {"status": "draft"},
        )

        scheduled = self.share_part(
            blog,
            scheduled_part,
            {
                "status": "scheduled",
                "scheduled_at": (
                    timezone.now() + timedelta(days=1)
                ).isoformat(),
            },
        )

        self.assertEqual(draft.status_code, 201)
        self.assertEqual(scheduled.status_code, 201)

        hidden_ids = {
            draft.json()["activity_id"],
            scheduled.json()["activity_id"],
        }

        visible_ids = {
            item["id"]
            for item in self.get_activity_feed_items()
        }

        self.assertTrue(
            hidden_ids.isdisjoint(visible_ids)
        )

    def test_create_part_does_not_create_new_activity(self):
        blog = self.create_blog()
        BlogAPITests.share_blog(self, blog)
        blog.refresh_from_db()
        activity_id = blog.activity_id
        activity_count = Activity.objects.count()

        part = self.create_part(blog)

        blog.refresh_from_db()

        self.assertEqual(part.blog_id, blog.id)
        self.assertEqual(part.position, 1)
        self.assertEqual(blog.activity_id, activity_id)
        self.assertEqual(Activity.objects.count(), activity_count)

    def test_multiple_parts_keep_order(self):
        blog = self.create_blog()

        first = self.create_part(blog, "Part 2")
        second = self.create_part(blog, "Part 3")
        third = self.create_part(blog, "Part 4")

        self.assertEqual(
            list(blog.parts.values_list("id", flat=True)),
            [first.id, second.id, third.id],
        )

        self.assertEqual(
            list(blog.parts.values_list("position", flat=True)),
            [1, 2, 3],
        )

    def test_edit_part_preserves_activity(self):
        blog = self.create_blog()
        BlogAPITests.share_blog(self, blog)
        blog.refresh_from_db()
        activity_id = blog.activity_id
        part = self.create_part(blog)

        response = self.patch_part(blog, part, {
            "title": "Updated Part",
            "content": "Updated content",
        })

        self.assertEqual(response.status_code, 200)

        part.refresh_from_db()
        blog.refresh_from_db()

        self.assertEqual(part.title, "Updated Part")
        self.assertEqual(blog.activity_id, activity_id)

    def test_publish_part(self):
        blog = self.create_blog()
        part = self.create_part(blog)
        activity_count = Activity.objects.count()

        response = self.patch_part(blog, part, {
            "status": "published",
        })

        self.assertEqual(response.status_code, 200)

        part.refresh_from_db()

        self.assertEqual(part.status, "published")
        self.assertIsNotNone(part.published_at)
        self.assertEqual(Activity.objects.count(), activity_count)

    def test_schedule_part(self):
        from datetime import timedelta
        from django.utils import timezone

        blog = self.create_blog()
        part = self.create_part(blog)

        scheduled_at = (
            timezone.now() + timedelta(days=1)
        ).isoformat()

        response = self.patch_part(blog, part, {
            "status": "scheduled",
            "scheduled_at": scheduled_at,
        })

        self.assertEqual(
            response.status_code,
            200,
            response.content,
        )

        part.refresh_from_db()

        self.assertEqual(part.status, "scheduled")
        self.assertIsNotNone(part.scheduled_at)
        self.assertIsNone(part.published_at)

    def test_reject_schedule_without_date(self):
        blog = self.create_blog()
        part = self.create_part(blog)

        response = self.patch_part(blog, part, {
            "status": "scheduled",
        })

        self.assertEqual(response.status_code, 400)

        part.refresh_from_db()

        self.assertEqual(part.status, "draft")

    def test_reader_sees_only_published_parts(self):
        from datetime import timedelta
        from django.utils import timezone

        blog = self.create_blog()

        draft = self.create_part(blog, "Draft")

        published = self.create_part(
            blog,
            "Published",
            "published",
        )

        response = self.post_part(blog, {
            "title": "Scheduled",
            "content": "Future content",
            "status": "scheduled",
            "scheduled_at": (
                timezone.now() + timedelta(days=1)
            ).isoformat(),
        })

        self.assertEqual(response.status_code, 201)

        response = self.client.get(
            self.parts_url(blog),
            **self.auth(self.other_identity),
        )

        self.assertEqual(response.status_code, 200)

        ids = [
            item["id"]
            for item in response.json()["results"]
        ]

        self.assertEqual(ids, [published.id])
        self.assertNotIn(draft.id, ids)

    def test_other_user_cannot_edit_or_delete_part(self):
        blog = self.create_blog()
        part = self.create_part(
            blog,
            status="published",
        )

        response = self.patch_part(
            blog,
            part,
            {"title": "Unauthorized"},
            self.other_identity,
        )

        self.assertEqual(response.status_code, 404)

        response = self.client.delete(
            self.part_url(blog, part),
            **self.auth(self.other_identity),
        )

        self.assertEqual(response.status_code, 404)

        part.refresh_from_db()

        self.assertEqual(part.title, "Part 2")

    def test_reorder_parts(self):
        blog = self.create_blog()

        first = self.create_part(blog, "Part 2")
        second = self.create_part(blog, "Part 3")
        third = self.create_part(blog, "Part 4")

        response = self.client.post(
            f"{self.parts_url(blog)}reorder/",
            data=json.dumps({
                "part_ids": [
                    third.id,
                    first.id,
                    second.id,
                ],
            }),
            content_type="application/json",
            **self.auth(self.identity),
        )

        self.assertEqual(
            response.status_code,
            200,
            response.content,
        )

        self.assertEqual(
            list(blog.parts.values_list("id", flat=True)),
            [third.id, first.id, second.id],
        )

    def test_reorder_rejects_missing_part(self):
        blog = self.create_blog()

        first = self.create_part(blog, "Part 2")
        second = self.create_part(blog, "Part 3")

        response = self.client.post(
            f"{self.parts_url(blog)}reorder/",
            data=json.dumps({
                "part_ids": [first.id],
            }),
            content_type="application/json",
            **self.auth(self.identity),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(blog.parts.count(), 2)

    def test_delete_part_preserves_blog_and_activity(self):
        blog = self.create_blog()
        BlogAPITests.share_blog(self, blog)
        blog.refresh_from_db()
        activity_id = blog.activity_id

        part = self.create_part(blog)

        response = self.client.delete(
            self.part_url(blog, part),
            **self.auth(self.identity),
        )

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            BlogPart.objects.filter(id=part.id).exists()
        )

        self.assertTrue(
            Blog.objects.filter(id=blog.id).exists()
        )

        self.assertTrue(
            Activity.objects.filter(id=activity_id).exists()
        )

    def test_part_subtitle_is_optional(self):
        blog = self.create_blog()

        response = self.post_part(blog, {
            "title": "",
            "content": "Test",
        })

        self.assertEqual(response.status_code, 201)
        self.assertEqual(blog.parts.count(), 1)

        part = blog.parts.get()

        self.assertEqual(part.title, "")
        self.assertEqual(part.content, "Test")
        self.assertEqual(part.position, 1)

    def test_invalid_part_subtitle_is_rejected(self):
        blog = self.create_blog()

        response = self.post_part(blog, {
            "title": "A" * 256,
            "content": "Test",
        })

        self.assertEqual(response.status_code, 400)
        self.assertEqual(blog.parts.count(), 0)


class BlogInteractionPreservationTests(TestCase):
    BASE_URL = BlogAPITests.BASE_URL

    setUp = BlogAPITests.setUp
    create_personal = BlogAPITests.create_personal
    auth = BlogAPITests.auth
    post_blog = BlogAPITests.post_blog
    patch_blog = BlogAPITests.patch_blog
    create_blog = BlogAPITests.create_blog

    def test_visibility_and_draft_changes_preserve_interactions(self):
        from django.contrib.contenttypes.models import ContentType
        from activity.models import (
            Activity,
            ActivityLike,
            ActivityComment,
            ActivitySave,
        )
        from blogs.models import Blog

        blog = self.create_blog()

        BlogAPITests.share_blog(self, blog)
        blog.refresh_from_db()

        activity = blog.activity

        actor_type = ContentType.objects.get_for_model(
            self.other_account
        )
        activity_type = ContentType.objects.get_for_model(
            activity
        )

        like = ActivityLike.objects.create(
            activity=activity,
            personal_account=self.other_account,
            actor_content_type=actor_type,
            actor_object_id=str(self.other_account.pk),
            created_by=self.other_identity,
        )

        comment = ActivityComment.objects.create(
            activity=activity,
            personal_account=self.other_account,
            actor_content_type=actor_type,
            actor_object_id=str(self.other_account.pk),
            created_by=self.other_identity,
            content="Existing comment",
        )

        save = ActivitySave.objects.create(
            actor_content_type=actor_type,
            actor_object_id=str(self.other_account.pk),
            target_content_type=activity_type,
            target_object_id=str(activity.pk),
            created_by=self.other_identity,
        )

        original_activity_id = activity.pk

        def assert_preserved(published):
            current_blog = Blog.objects.get(pk=blog.pk)
            current_activity = Activity.objects.get(
                pk=original_activity_id
            )

            self.assertEqual(
                current_blog.activity_id,
                original_activity_id,
            )

            self.assertEqual(
                current_activity.is_published,
                published,
            )

            self.assertTrue(
                ActivityLike.objects.filter(
                    pk=like.pk,
                    activity=current_activity,
                ).exists()
            )

            self.assertTrue(
                ActivityComment.objects.filter(
                    pk=comment.pk,
                    activity=current_activity,
                    content="Existing comment",
                ).exists()
            )

            self.assertTrue(
                ActivitySave.objects.filter(
                    pk=save.pk,
                    target_content_type=activity_type,
                    target_object_id=str(original_activity_id),
                ).exists()
            )

            self.assertEqual(
                Activity.objects.filter(
                    personal_account=self.account,
                    activity_type="blog",
                ).count(),
                1,
            )

        assert_preserved(True)

        transitions = [
            ({"visibility": "only_me"}, True),
            ({"visibility": "public"}, True),
            ({"is_published": False}, True),
            ({"is_published": True}, True),
        ]

        for data, expected in transitions:
            with self.subTest(data=data):
                response = self.patch_blog(
                    blog.pk,
                    data,
                )

                self.assertEqual(
                    response.status_code,
                    200,
                    response.content,
                )

                assert_preserved(expected)

        for published in [False, True]:
            with self.subTest(activity_published=published):
                BlogAPITests.share_blog(
                    self,
                    blog,
                    data={"is_published": published},
                    expected=200,
                )

                assert_preserved(published)


class BlogScheduleValidationTests(TestCase):

    def make_blog(self):
        from blogs.models import Blog

        return Blog(
            title="Schedule Test",
            content="Content",
            is_published=False,
        )

    def test_schedule_blog(self):
        from datetime import timedelta
        from django.utils import timezone
        from blogs.services import apply_blog_publish_state

        blog = self.make_blog()
        future = timezone.now() + timedelta(days=2)

        error = apply_blog_publish_state(blog, {
            "scheduled_at": future.isoformat(),
        })

        self.assertIsNone(error)
        self.assertFalse(blog.is_published)
        self.assertEqual(blog.scheduled_at, future)

    def test_publish_now(self):
        from blogs.services import apply_blog_publish_state

        blog = self.make_blog()

        error = apply_blog_publish_state(blog, {
            "is_published": True,
        })

        self.assertIsNone(error)
        self.assertTrue(blog.is_published)
        self.assertIsNotNone(blog.published_at)
        self.assertIsNone(blog.scheduled_at)

    def test_cancel_schedule(self):
        from datetime import timedelta
        from django.utils import timezone
        from blogs.services import apply_blog_publish_state

        blog = self.make_blog()
        blog.scheduled_at = timezone.now() + timedelta(days=1)

        error = apply_blog_publish_state(blog, {
            "scheduled_at": None,
        })

        self.assertIsNone(error)
        self.assertFalse(blog.is_published)
        self.assertIsNone(blog.scheduled_at)

    def test_reject_past_schedule(self):
        from datetime import timedelta
        from django.utils import timezone
        from blogs.services import apply_blog_publish_state

        blog = self.make_blog()
        past = timezone.now() - timedelta(days=1)

        error = apply_blog_publish_state(blog, {
            "scheduled_at": past.isoformat(),
        })

        self.assertIsNotNone(error)

    def test_reject_naive_schedule(self):
        from blogs.services import apply_blog_publish_state

        blog = self.make_blog()

        error = apply_blog_publish_state(blog, {
            "scheduled_at": "2027-01-10T10:00:00",
        })

        self.assertIsNotNone(error)

    def test_reject_schedule_and_publish_together(self):
        from datetime import timedelta
        from django.utils import timezone
        from blogs.services import apply_blog_publish_state

        blog = self.make_blog()
        future = timezone.now() + timedelta(days=1)

        error = apply_blog_publish_state(blog, {
            "is_published": True,
            "scheduled_at": future.isoformat(),
        })

        self.assertIsNotNone(error)


class CentralPublishingEngineTests(TestCase):
    setUp = BlogAPITests.setUp
    create_personal = BlogAPITests.create_personal

    def run_engine(self):
        from io import StringIO
        from django.core.management import call_command

        output = StringIO()
        call_command("publish_scheduled_content", stdout=output)
        return output.getvalue()

    def make_blog(self, published=False, scheduled_at=None):
        from blogs.models import Blog

        return Blog.objects.create(
            author=self.account,
            title="Scheduled Blog",
            content="Blog content",
            visibility="public",
            is_published=published,
            scheduled_at=scheduled_at,
        )

    def make_activity(self, published=False, scheduled_at=None):
        from activity.models import Activity

        return Activity.objects.create(
            personal_account=self.account,
            created_by=self.identity,
            content="Activity content",
            is_published=published,
            scheduled_at=scheduled_at,
        )

    def make_part(self, parent, scheduled_at):
        from blogs.models import Blog, BlogPart
        from activity.models import ActivityPart

        data = {
            "title": "Scheduled Part",
            "content": "Part content",
            "position": 1,
            "status": "scheduled",
            "scheduled_at": scheduled_at,
        }

        if isinstance(parent, Blog):
            return BlogPart.objects.create(blog=parent, **data)

        return ActivityPart.objects.create(activity=parent, **data)

    def test_due_blog_does_not_publish_draft_activity(self):
        from datetime import timedelta
        from django.utils import timezone
        from blogs.services import prepare_blog_activity

        due = timezone.now() - timedelta(minutes=2)
        blog = self.make_blog(scheduled_at=due)

        activity = prepare_blog_activity(blog)
        activity.save()

        blog.activity = activity
        blog.save(update_fields=["activity"])

        self.run_engine()

        blog.refresh_from_db()
        activity.refresh_from_db()

        self.assertTrue(blog.is_published)
        self.assertIsNone(blog.scheduled_at)
        self.assertIsNotNone(blog.published_at)

        self.assertEqual(blog.activity_id, activity.id)
        self.assertFalse(activity.is_published)
        self.assertIsNone(activity.published_at)
        self.assertIsNone(activity.scheduled_at)

    def test_activity_and_part_publish_atomically(self):
        from datetime import timedelta
        from django.utils import timezone

        due = timezone.now() - timedelta(minutes=2)
        activity = self.make_activity(scheduled_at=due)
        part = self.make_part(activity, due)

        self.run_engine()

        activity.refresh_from_db()
        part.refresh_from_db()

        self.assertTrue(activity.is_published)
        self.assertEqual(part.status, "published")
        self.assertEqual(
            activity.published_at,
            part.published_at,
        )
        self.assertIsNone(activity.scheduled_at)
        self.assertIsNone(part.scheduled_at)

    def test_activity_rollback_when_part_publish_fails(self):
        from datetime import timedelta
        from unittest.mock import patch
        from django.utils import timezone
        from activity.models import ActivityPart

        due = timezone.now() - timedelta(minutes=2)
        activity = self.make_activity(scheduled_at=due)
        part = self.make_part(activity, due)

        with patch.object(
            ActivityPart,
            "save",
            side_effect=RuntimeError("Simulated publish failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.run_engine()

        activity.refresh_from_db()
        part.refresh_from_db()

        self.assertFalse(activity.is_published)
        self.assertEqual(part.status, "scheduled")
        self.assertEqual(activity.scheduled_at, due)
        self.assertEqual(part.scheduled_at, due)
        self.assertIsNone(activity.published_at)
        self.assertIsNone(part.published_at)

    def test_future_part_does_not_publish_early(self):
        from datetime import timedelta
        from django.utils import timezone

        now = timezone.now()
        due = now - timedelta(minutes=2)
        future = now + timedelta(days=1)

        activity = self.make_activity(scheduled_at=due)
        part = self.make_part(activity, future)

        self.run_engine()

        activity.refresh_from_db()
        part.refresh_from_db()

        self.assertTrue(activity.is_published)
        self.assertEqual(part.status, "scheduled")
        self.assertEqual(part.scheduled_at, future)

    def test_due_part_publishes_on_existing_activity(self):
        from datetime import timedelta
        from django.utils import timezone

        due = timezone.now() - timedelta(minutes=2)

        activity = self.make_activity(published=True)
        part = self.make_part(activity, due)

        self.run_engine()

        activity.refresh_from_db()
        part.refresh_from_db()

        self.assertTrue(activity.is_published)
        self.assertEqual(part.status, "published")
        self.assertIsNone(part.scheduled_at)
        self.assertIsNotNone(part.published_at)

    def test_due_activity_is_published(self):
        from datetime import timedelta
        from django.utils import timezone

        due = timezone.now() - timedelta(minutes=2)
        activity = self.make_activity(scheduled_at=due)

        self.run_engine()
        activity.refresh_from_db()

        self.assertTrue(activity.is_published)
        self.assertIsNone(activity.scheduled_at)
        self.assertIsNotNone(activity.published_at)

    def test_future_and_draft_content_remains_unpublished(self):
        from datetime import timedelta
        from django.utils import timezone

        future = timezone.now() + timedelta(days=1)

        future_blog = self.make_blog(scheduled_at=future)
        draft_blog = self.make_blog()

        future_activity = self.make_activity(scheduled_at=future)
        draft_activity = self.make_activity()

        self.run_engine()

        for item in [
            future_blog,
            draft_blog,
            future_activity,
            draft_activity,
        ]:
            item.refresh_from_db()
            self.assertFalse(item.is_published)

    def test_due_blog_part_is_published(self):
        from datetime import timedelta
        from django.utils import timezone

        blog = self.make_blog(published=True)
        due = timezone.now() - timedelta(minutes=2)
        part = self.make_part(blog, due)

        self.run_engine()
        part.refresh_from_db()

        self.assertEqual(part.status, "published")
        self.assertIsNone(part.scheduled_at)
        self.assertIsNotNone(part.published_at)

    def test_due_activity_part_is_published(self):
        from datetime import timedelta
        from django.utils import timezone

        activity = self.make_activity(published=True)
        due = timezone.now() - timedelta(minutes=2)
        part = self.make_part(activity, due)

        self.run_engine()
        part.refresh_from_db()

        self.assertEqual(part.status, "published")
        self.assertIsNone(part.scheduled_at)
        self.assertIsNotNone(part.published_at)

    def test_parts_wait_until_parent_is_published(self):
        from datetime import timedelta
        from django.utils import timezone

        due = timezone.now() - timedelta(minutes=2)

        blog = self.make_blog()
        activity = self.make_activity()

        blog_part = self.make_part(blog, due)
        activity_part = self.make_part(activity, due)

        self.run_engine()

        blog_part.refresh_from_db()
        activity_part.refresh_from_db()

        self.assertEqual(blog_part.status, "scheduled")
        self.assertEqual(activity_part.status, "scheduled")

    def test_engine_is_idempotent(self):
        from datetime import timedelta
        from django.utils import timezone
        from activity.models import Activity

        due = timezone.now() - timedelta(minutes=2)
        blog = self.make_blog(scheduled_at=due)
        activity = self.make_activity(scheduled_at=due)

        blog.activity = activity
        blog.save(update_fields=["activity"])

        self.run_engine()

        blog.refresh_from_db()
        activity.refresh_from_db()

        blog_published_at = blog.published_at
        activity_published_at = activity.published_at
        linked_activity_id = blog.activity_id

        self.run_engine()

        blog.refresh_from_db()
        activity.refresh_from_db()

        self.assertEqual(blog.published_at, blog_published_at)
        self.assertEqual(activity.published_at, activity_published_at)
        self.assertEqual(blog.activity_id, linked_activity_id)

        self.assertEqual(
            Activity.objects.filter(id=linked_activity_id).count(),
            1,
        )

    def test_due_linked_activity_is_published_independently(self):
        from datetime import timedelta
        from django.utils import timezone
        from blogs.services import prepare_blog_activity
        from activity.models import Activity

        due = timezone.now() - timedelta(minutes=2)
        future = timezone.now() + timedelta(days=1)

        blog = self.make_blog(published=True)
        activity = prepare_blog_activity(blog)
        activity.save()

        blog.activity = activity
        blog.save(update_fields=["activity"])
        blog.refresh_from_db()

        activity_id = blog.activity_id

        Blog = type(blog)

        Blog.objects.filter(id=blog.id).update(
            is_published=False,
            scheduled_at=future,
        )

        Activity.objects.filter(id=activity_id).update(
            is_published=False,
            scheduled_at=due,
        )

        self.run_engine()

        blog.refresh_from_db()
        linked = Activity.objects.get(id=activity_id)

        self.assertFalse(blog.is_published)
        self.assertEqual(blog.scheduled_at, future)
        self.assertTrue(linked.is_published)
        self.assertIsNone(linked.scheduled_at)
        self.assertIsNotNone(linked.published_at)



class InstitutionBlogPartAPITests(TestCase):
    BASE_URL = BlogAPITests.BASE_URL
    setUp = BlogAPITests.setUp
    create_personal = BlogAPITests.create_personal
    auth = BlogAPITests.auth
    post_blog = BlogAPITests.post_blog

    def create_institution_blog(self):
        response = self.post_blog(
            {
                "title": "Institution Blog",
                "content": "Institution Content",
                "visibility": "public",
                "is_published": True,
            },
            self.institution_identity,
        )
        self.assertEqual(response.status_code, 201, response.content)
        return Blog.objects.get(id=response.json()["id"])

    def create_institution_part(self, blog, title="Institution Part"):
        response = self.client.post(
            f"/api/blogs/{blog.id}/parts/",
            data=json.dumps({
                "title": title,
                "content": "Institution part content",
                "status": "draft",
            }),
            content_type="application/json",
            **self.auth(self.institution_identity),
        )
        self.assertEqual(response.status_code, 201, response.content)
        return BlogPart.objects.get(id=response.json()["id"])

    def test_institution_can_create_edit_and_delete_part(self):
        blog = self.create_institution_blog()
        part = self.create_institution_part(blog)

        response = self.client.patch(
            f"/api/blogs/{blog.id}/parts/{part.id}/",
            data=json.dumps({"title": "Updated Institution Part"}),
            content_type="application/json",
            **self.auth(self.institution_identity),
        )
        self.assertEqual(response.status_code, 200, response.content)

        part.refresh_from_db()
        self.assertEqual(part.title, "Updated Institution Part")

        response = self.client.delete(
            f"/api/blogs/{blog.id}/parts/{part.id}/",
            **self.auth(self.institution_identity),
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(BlogPart.objects.filter(id=part.id).exists())

    def test_institution_can_reorder_parts(self):
        blog = self.create_institution_blog()
        first = self.create_institution_part(blog, "First")
        second = self.create_institution_part(blog, "Second")
        third = self.create_institution_part(blog, "Third")

        response = self.client.post(
            f"/api/blogs/{blog.id}/parts/reorder/",
            data=json.dumps({
                "part_ids": [third.id, first.id, second.id],
            }),
            content_type="application/json",
            **self.auth(self.institution_identity),
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            list(blog.parts.values_list("id", flat=True)),
            [third.id, first.id, second.id],
        )

    def test_institution_part_share_uses_institution_publisher(self):
        blog = self.create_institution_blog()
        part = self.create_institution_part(blog)

        response = self.client.post(
            f"/api/blogs/{blog.id}/parts/{part.id}/share/",
            data=json.dumps({}),
            content_type="application/json",
            **self.auth(self.institution_identity),
        )

        self.assertEqual(response.status_code, 201, response.content)

        activity = Activity.objects.get(id=response.json()["activity_id"])
        self.assertEqual(activity.institution, self.institution)
        self.assertIsNone(activity.personal_account)
        self.assertEqual(activity.category, Activity.ActivityCategory.EDUCATION)
        self.assertEqual(activity.publisher, self.institution)
        self.assertEqual(activity.created_by, self.institution_identity)

    def test_personal_account_cannot_edit_institution_part(self):
        blog = self.create_institution_blog()
        part = self.create_institution_part(blog)

        response = self.client.patch(
            f"/api/blogs/{blog.id}/parts/{part.id}/",
            data=json.dumps({"title": "Unauthorized Edit"}),
            content_type="application/json",
            **self.auth(self.identity),
        )

        self.assertEqual(response.status_code, 404)
        part.refresh_from_db()
        self.assertEqual(part.title, "Institution Part")

    def create_institution_gallery_image(self, privacy="public"):
        workspace = AccountType.objects.get(
            identity=self.institution_identity,
            account_type=AccountType.Type.INSTITUTION,
        )
        return GalleryMedia.objects.create(
            owner=workspace,
            file=f"test/institution_blog_image_{GalleryMedia.objects.count()}.jpg",
            privacy=privacy,
        )

    def test_institution_can_attach_own_gallery_image_to_part(self):
        blog = self.create_institution_blog()
        image = self.create_institution_gallery_image()

        response = self.client.post(
            f"/api/blogs/{blog.id}/parts/",
            data=json.dumps({
                "title": "Part with Institution Image",
                "content": "Institution content",
                "media_ids": [image.id],
            }),
            content_type="application/json",
            **self.auth(self.institution_identity),
        )

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["media_ids"], [image.id])

    def test_institution_cannot_attach_personal_gallery_image(self):
        blog = self.create_institution_blog()
        image = BlogAPITests.create_gallery_image(self)

        response = self.client.post(
            f"/api/blogs/{blog.id}/parts/",
            data=json.dumps({
                "title": "Invalid Personal Image",
                "content": "Institution content",
                "media_ids": [image.id],
            }),
            content_type="application/json",
            **self.auth(self.institution_identity),
        )

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(blog.parts.count(), 0)

    def test_institution_can_create_blog_with_own_cover_image(self):
        image = self.create_institution_gallery_image()

        response = self.post_blog({
            "title": "Institution Cover Test",
            "content": "Institution content",
            "cover_image_id": image.id,
        }, self.institution_identity)

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["cover_image_id"], image.id)

    def test_institution_can_create_blog_with_own_media(self):
        image = self.create_institution_gallery_image()

        response = self.post_blog({
            "title": "Institution Media Test",
            "content": "Institution content",
            "media_ids": [image.id],
        }, self.institution_identity)

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["media_ids"], [image.id])

    def test_institution_cannot_use_personal_image_as_cover(self):
        image = BlogAPITests.create_gallery_image(self)

        response = self.post_blog({
            "title": "Invalid Institution Cover",
            "content": "Institution content",
            "cover_image_id": image.id,
        }, self.institution_identity)

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Blog.objects.count(), 0)

    def test_institution_cannot_use_personal_image_as_blog_media(self):
        image = BlogAPITests.create_gallery_image(self)

        response = self.post_blog({
            "title": "Invalid Institution Media",
            "content": "Institution content",
            "media_ids": [image.id],
        }, self.institution_identity)

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Blog.objects.count(), 0)
        self.assertEqual(BlogMedia.objects.count(), 0)
