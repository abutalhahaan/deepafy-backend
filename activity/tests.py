from datetime import timedelta
from django.test import TestCase, override_settings
from django.utils import timezone
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.conf import settings
from PIL import Image
from io import BytesIO
import tempfile
from django.urls import reverse
from django.contrib.contenttypes.models import ContentType

from rest_framework_simplejwt.tokens import RefreshToken

from identity.models import (
    AccountType,
    PersonalAccount,
    ProfessionalAccount,
    UserIdentity,
)
from companies.models import Country, Region
from institution.models import (
    InstitutionProfile,
    InstitutionType,
    InstitutionTypeGroup,
)
from .models import Activity, ActivityLike, ActivityComment, ActivityAppearance
from core.models import FeatureAccessControl


class ActivityCentralEngineAPITests(TestCase):
    def setUp(self):
        region = Region.objects.create(name="Activity Test Region")
        country = Country.objects.create(
            region=region,
            name="Activity Test Country",
            code="ATC",
        )

        self.accounts = {}

        for account_type in (
            AccountType.Type.PERSONAL,
            AccountType.Type.PROFESSIONAL,
            AccountType.Type.INSTITUTION,
        ):
            identity = UserIdentity.objects.create(
                email=f"activity-{account_type}@example.com",
                username=f"activity_{account_type}",
                status=UserIdentity.Status.ACTIVE,
            )

            AccountType.objects.create(
                identity=identity,
                account_type=account_type,
                is_primary=True,
                is_active=True,
            )

            if account_type == AccountType.Type.PERSONAL:
                account = PersonalAccount.objects.create(
                    identity=identity,
                    display_name="Activity Personal",
                    username="activity_personal",
                )
            elif account_type == AccountType.Type.PROFESSIONAL:
                account = ProfessionalAccount.objects.create(
                    identity=identity,
                    professional_title="Test Professional",
                )
            else:
                group = InstitutionTypeGroup.objects.create(
                    name="Activity Test Group",
                )
                institution_type = InstitutionType.objects.create(
                    group=group,
                    name="Activity Test Institution Type",
                )
                account = InstitutionProfile.objects.create(
                    identity=identity,
                    institution_name="Activity Test Institution",
                    institution_type=institution_type,
                    country=country,
                )

            self.accounts[account_type] = {
                "identity": identity,
                "account": account,
                "content_type": ContentType.objects.get_for_model(account),
            }

    def auth_headers(self, account_type):
        identity = self.accounts[account_type]["identity"]
        token = RefreshToken.for_user(identity).access_token
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def create_activity(self, account_type):
        category = {
            AccountType.Type.PERSONAL: "personal",
            AccountType.Type.PROFESSIONAL: "professional",
            AccountType.Type.INSTITUTION: "education",
        }[account_type]

        response = self.client.post(
            reverse("activity-create"),
            data={
                "activity_type": "status",
                "category": category,
                "content": f"Post from {account_type}",
            },
            content_type="application/json",
            **self.auth_headers(account_type),
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        return response.json()

    def test_central_dashboard_engagement_for_personal_account(self):
        account_type = AccountType.Type.PERSONAL
        self.create_activity(account_type)

        response = self.client.get(
            reverse("central-dashboard-engagement"),
            {"period": "all"},
            **self.auth_headers(account_type),
            HTTP_X_DEEPAFY_WORKSPACE=account_type,
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.data["account"]["type"], account_type)
        self.assertEqual(
            response.data["engagement"]["totals"],
            {"likes": 0, "comments": 0, "shares": 0},
        )

    def test_central_dashboard_engagement_for_institution_account(self):
        account_type = AccountType.Type.INSTITUTION
        self.create_activity(account_type)

        response = self.client.get(
            reverse("central-dashboard-engagement"),
            {"period": "all"},
            **self.auth_headers(account_type),
            HTTP_X_DEEPAFY_WORKSPACE=account_type,
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.data["account"]["type"], account_type)
        self.assertEqual(
            response.data["engagement"]["totals"],
            {"likes": 0, "comments": 0, "shares": 0},
        )

    def test_central_dashboard_rejects_professional_workspace(self):
        account_type = AccountType.Type.PROFESSIONAL

        response = self.client.get(
            reverse("central-dashboard-engagement"),
            {"period": "all"},
            **self.auth_headers(account_type),
            HTTP_X_DEEPAFY_WORKSPACE=account_type,
        )

        self.assertEqual(response.status_code, 403)

    def test_central_dashboard_rejects_invalid_period(self):
        account_type = AccountType.Type.PERSONAL

        response = self.client.get(
            reverse("central-dashboard-engagement"),
            {"period": "invalid"},
            **self.auth_headers(account_type),
            HTTP_X_DEEPAFY_WORKSPACE=account_type,
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("allowed_periods", response.data)

    def test_central_dashboard_requires_authentication(self):
        response = self.client.get(
            reverse("central-dashboard-engagement"),
            {"period": "all"},
        )

        self.assertEqual(response.status_code, 401)

    def test_central_dashboard_counts_real_engagement(self):
        original = self.create_activity(AccountType.Type.PERSONAL)
        activity_id = original["id"]

        like_response = self.client.post(
            reverse("activity-like", args=[activity_id]),
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
            HTTP_X_DEEPAFY_WORKSPACE=AccountType.Type.PROFESSIONAL,
        )
        self.assertEqual(like_response.status_code, 200)

        comment_response = self.client.post(
            reverse("activity-comments", args=[activity_id]),
            data={"content": "Central dashboard test comment"},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.INSTITUTION),
            HTTP_X_DEEPAFY_WORKSPACE=AccountType.Type.INSTITUTION,
        )
        self.assertEqual(
            comment_response.status_code,
            201,
            comment_response.content.decode(),
        )

        share_response = self.client.post(
            reverse("activity-share", args=[activity_id]),
            data={"content": "Central dashboard test share"},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.INSTITUTION),
            HTTP_X_DEEPAFY_WORKSPACE=AccountType.Type.INSTITUTION,
        )
        self.assertEqual(
            share_response.status_code,
            201,
            share_response.content.decode(),
        )

        dashboard_response = self.client.get(
            reverse("central-dashboard-engagement"),
            {"period": "all"},
            **self.auth_headers(AccountType.Type.PERSONAL),
            HTTP_X_DEEPAFY_WORKSPACE=AccountType.Type.PERSONAL,
        )

        self.assertEqual(
            dashboard_response.status_code,
            200,
            dashboard_response.content.decode(),
        )
        engagement = dashboard_response.data["engagement"]

        self.assertEqual(
            engagement["totals"],
            {"likes": 1, "comments": 1, "shares": 1},
        )
        self.assertEqual(engagement["most_liked"][0]["id"], activity_id)
        self.assertEqual(engagement["most_commented"][0]["id"], activity_id)
        self.assertEqual(engagement["most_shared"][0]["id"], activity_id)

    def test_central_dashboard_period_filters_interaction_timestamps(self):
        original = self.create_activity(AccountType.Type.PERSONAL)
        activity_id = original["id"]

        like_response = self.client.post(
            reverse("activity-like", args=[activity_id]),
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
            HTTP_X_DEEPAFY_WORKSPACE=AccountType.Type.PROFESSIONAL,
        )
        self.assertEqual(like_response.status_code, 200)

        comment_response = self.client.post(
            reverse("activity-comments", args=[activity_id]),
            data={"content": "Recent comment"},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.INSTITUTION),
            HTTP_X_DEEPAFY_WORKSPACE=AccountType.Type.INSTITUTION,
        )
        self.assertEqual(comment_response.status_code, 201)

        share_response = self.client.post(
            reverse("activity-share", args=[activity_id]),
            data={"content": "Old share"},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.INSTITUTION),
            HTTP_X_DEEPAFY_WORKSPACE=AccountType.Type.INSTITUTION,
        )
        self.assertEqual(share_response.status_code, 201)

        old_timestamp = timezone.now() - timedelta(days=10)

        ActivityLike.objects.filter(
            activity_id=activity_id,
        ).update(created_at=old_timestamp)

        Activity.objects.filter(
            shared_from_id=activity_id,
        ).update(created_at=old_timestamp)

        recent_response = self.client.get(
            reverse("central-dashboard-engagement"),
            {"period": "7d"},
            **self.auth_headers(AccountType.Type.PERSONAL),
            HTTP_X_DEEPAFY_WORKSPACE=AccountType.Type.PERSONAL,
        )

        self.assertEqual(
            recent_response.status_code,
            200,
            recent_response.content.decode(),
        )
        self.assertEqual(
            recent_response.data["engagement"]["totals"],
            {"likes": 0, "comments": 1, "shares": 0},
        )
        self.assertEqual(
            recent_response.data["engagement"]["trend_granularity"],
            "day",
        )

        all_response = self.client.get(
            reverse("central-dashboard-engagement"),
            {"period": "all"},
            **self.auth_headers(AccountType.Type.PERSONAL),
            HTTP_X_DEEPAFY_WORKSPACE=AccountType.Type.PERSONAL,
        )

        self.assertEqual(all_response.status_code, 200)
        self.assertEqual(
            all_response.data["engagement"]["totals"],
            {"likes": 1, "comments": 1, "shares": 1},
        )

    def test_create_assigns_correct_publisher_and_operator(self):
        for account_type, account_data in self.accounts.items():
            with self.subTest(account_type=account_type):
                result = self.create_activity(account_type)
                activity = Activity.objects.get(id=result["id"])

                self.assertEqual(
                    activity.publisher_content_type,
                    account_data["content_type"],
                )
                self.assertEqual(
                    activity.publisher_object_id,
                    str(account_data["account"].pk),
                )
                self.assertEqual(
                    activity.created_by,
                    account_data["identity"],
                )
                self.assertEqual(
                    result["operator"]["id"],
                    account_data["identity"].id,
                )

    def test_like_and_unlike_use_account_actor(self):
        activity_result = self.create_activity(AccountType.Type.PERSONAL)
        activity_id = activity_result["id"]
        actor_data = self.accounts[AccountType.Type.PROFESSIONAL]

        url = reverse("activity-like", args=[activity_id])

        response = self.client.post(
            url,
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(response.status_code, 200)

        like = ActivityLike.objects.get(activity_id=activity_id)
        self.assertEqual(like.actor_content_type, actor_data["content_type"])
        self.assertEqual(
            like.actor_object_id,
            str(actor_data["account"].pk),
        )
        self.assertEqual(like.created_by, actor_data["identity"])
        self.assertTrue(response.json()["liked"])

        response = self.client.post(
            url,
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["liked"])
        self.assertFalse(
            ActivityLike.objects.filter(activity_id=activity_id).exists()
        )

    def test_comment_and_reply_use_account_actor(self):
        activity_result = self.create_activity(AccountType.Type.INSTITUTION)
        activity_id = activity_result["id"]
        actor_data = self.accounts[AccountType.Type.INSTITUTION]
        url = reverse("activity-comments", args=[activity_id])
        headers = self.auth_headers(AccountType.Type.INSTITUTION)

        response = self.client.post(
            url,
            data={"content": "Test comment"},
            content_type="application/json",
            **headers,
        )
        self.assertEqual(response.status_code, 201, response.content.decode())

        comment = ActivityComment.objects.get(id=response.json()["id"])
        self.assertEqual(
            comment.actor_content_type,
            actor_data["content_type"],
        )
        self.assertEqual(comment.actor_object_id, str(actor_data["account"].pk))
        self.assertEqual(comment.created_by, actor_data["identity"])

        response = self.client.post(
            url,
            data={
                "content": "Test reply",
                "parent_id": comment.id,
            },
            content_type="application/json",
            **headers,
        )
        self.assertEqual(response.status_code, 201, response.content.decode())

        reply = ActivityComment.objects.get(id=response.json()["id"])
        self.assertEqual(reply.parent_id, comment.id)
        self.assertEqual(reply.actor_content_type, actor_data["content_type"])
        self.assertEqual(reply.created_by, actor_data["identity"])

        response = self.client.get(url, **headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["results"]), 1)
        self.assertEqual(len(response.json()["results"][0]["replies"]), 1)

    def test_feed_returns_all_supported_account_publishers(self):
        created = {}
        for account_type in self.accounts:
            created[account_type] = self.create_activity(account_type)

        response = self.client.get(
            reverse("activity-feed"),
            **self.auth_headers(AccountType.Type.PERSONAL),
        )
        self.assertEqual(response.status_code, 200)

        results = response.json()["results"]
        result_ids = {item["id"] for item in results}

        for item in created.values():
            self.assertIn(item["id"], result_ids)

        for item in results:
            if item["id"] in result_ids:
                self.assertIn("operator", item)
                self.assertIn("account_type", item["author"])

    def test_institution_create_legacy_endpoint_uses_central_publisher(self):
        response = self.client.post(
            reverse("institution-activity-create"),
            data={
                "activity_type": "announcement",
                "category": "education",
                "content": "Institution announcement",
            },
            content_type="application/json",
            **self.auth_headers(AccountType.Type.INSTITUTION),
        )
        self.assertEqual(response.status_code, 201, response.content.decode())

        activity = Activity.objects.get(id=response.json()["id"])
        institution_data = self.accounts[AccountType.Type.INSTITUTION]

        self.assertEqual(
            activity.publisher_content_type,
            institution_data["content_type"],
        )
        self.assertEqual(
            activity.publisher_object_id,
            str(institution_data["account"].pk),
        )
        self.assertEqual(
            activity.created_by,
            institution_data["identity"],
        )
        self.assertEqual(
            response.json()["operator"]["id"],
            institution_data["identity"].id,
        )

    def test_personal_account_cannot_use_institution_create_endpoint(self):
        response = self.client.post(
            reverse("institution-activity-create"),
            data={
                "activity_type": "announcement",
                "category": "education",
                "content": "Unauthorized institution post",
            },
            content_type="application/json",
            **self.auth_headers(AccountType.Type.PERSONAL),
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Activity.objects.count(), 0)

    def test_profile_feed_returns_only_selected_account_activities(self):
        for account_type, account_data in self.accounts.items():
            with self.subTest(account_type=account_type):
                created = self.create_activity(account_type)
                account = account_data["account"]
                username = (
                    account.username
                    if account_type == AccountType.Type.PERSONAL
                    else account_data["identity"].username
                )

                response = self.client.get(
                    reverse(
                        "account-activity-profile-feed",
                        args=[account_type, username],
                    ),
                    **self.auth_headers(AccountType.Type.PERSONAL),
                )
                self.assertEqual(
                    response.status_code, 200, response.content.decode()
                )
                results = response.json()["results"]
                self.assertEqual(
                    [item["id"] for item in results], [created["id"]]
                )
                self.assertEqual(
                    results[0]["author"]["account_type"], account_type
                )
                self.assertIn("operator", results[0])

    def test_account_can_share_original_post_once(self):
        original = self.create_activity(AccountType.Type.PERSONAL)

        response = self.client.post(
            reverse("activity-share", args=[original["id"]]),
            data={"content": "Shared by professional account"},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(response.status_code, 201, response.content.decode())

        shared = Activity.objects.get(id=response.json()["id"])
        professional = self.accounts[AccountType.Type.PROFESSIONAL]

        self.assertEqual(shared.shared_from_id, original["id"])
        self.assertEqual(shared.publisher_object_id, str(professional["account"].pk))
        self.assertEqual(shared.created_by, professional["identity"])
        self.assertEqual(response.json()["share_count"], 1)

        duplicate = self.client.post(
            reverse("activity-share", args=[original["id"]]),
            data={"content": "Duplicate share"},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(
            Activity.objects.filter(shared_from_id=original["id"]).count(),
            1,
        )

    def test_different_accounts_can_share_same_original_post(self):
        original = self.create_activity(AccountType.Type.PERSONAL)

        for account_type in (
            AccountType.Type.PROFESSIONAL,
            AccountType.Type.INSTITUTION,
        ):
            response = self.client.post(
                reverse("activity-share", args=[original["id"]]),
                data={},
                content_type="application/json",
                **self.auth_headers(account_type),
            )
            self.assertEqual(response.status_code, 201, response.content.decode())

        self.assertEqual(
            Activity.objects.filter(shared_from_id=original["id"]).count(),
            2,
        )
        self.assertEqual(response.json()["share_count"], 2)

    def test_share_delete_permissions_and_reshare(self):
        original = self.create_activity(AccountType.Type.PERSONAL)

        created = self.client.post(
            reverse("activity-share", args=[original["id"]]),
            data={},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(created.status_code, 201, created.content.decode())
        shared_id = created.json()["id"]

        forbidden = self.client.delete(
            reverse("activity-share", args=[shared_id]),
            **self.auth_headers(AccountType.Type.INSTITUTION),
        )
        self.assertEqual(forbidden.status_code, 403)
        self.assertTrue(Activity.objects.filter(id=shared_id).exists())

        deleted = self.client.delete(
            reverse("activity-share", args=[shared_id]),
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(deleted.status_code, 200, deleted.content.decode())
        self.assertEqual(deleted.json()["share_count"], 0)
        self.assertFalse(Activity.objects.filter(id=shared_id).exists())

        reshared = self.client.post(
            reverse("activity-share", args=[original["id"]]),
            data={},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(reshared.status_code, 201, reshared.content.decode())
        self.assertEqual(reshared.json()["share_count"], 1)

    def test_feed_includes_shared_post_preview_and_share_counts(self):
        original = self.create_activity(AccountType.Type.PERSONAL)
        shared = self.client.post(
            reverse("activity-share", args=[original["id"]]),
            data={"content": "A note on this share"},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(shared.status_code, 201, shared.content.decode())

        response = self.client.get(
            reverse("activity-feed"),
            **self.auth_headers(AccountType.Type.PERSONAL),
        )
        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        shared_item = next(x for x in results if x["id"] == shared.json()["id"])
        original_item = next(x for x in results if x["id"] == original["id"])

        self.assertEqual(shared_item["activity_type"], "share")
        self.assertEqual(shared_item["content"], "A note on this share")
        self.assertEqual(shared_item["shared_from"]["id"], original["id"])
        self.assertEqual(shared_item["shared_from"]["content"], "Post from personal")
        self.assertEqual(shared_item["shared_from"]["author"]["account_type"], "personal")
        self.assertEqual(shared_item["share_count"], 0)
        self.assertEqual(original_item["share_count"], 1)

    def test_share_is_hidden_when_original_is_unpublished(self):
        original = self.create_activity(AccountType.Type.PERSONAL)
        shared = self.client.post(
            reverse("activity-share", args=[original["id"]]),
            data={},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(shared.status_code, 201, shared.content.decode())

        Activity.objects.filter(id=original["id"]).update(is_published=False)

        response = self.client.get(
            reverse("activity-feed"),
            **self.auth_headers(AccountType.Type.PERSONAL),
        )
        self.assertEqual(response.status_code, 200)
        result_ids = {x["id"] for x in response.json()["results"]}
        self.assertNotIn(original["id"], result_ids)
        self.assertNotIn(shared.json()["id"], result_ids)

    def test_deleting_original_cascades_to_shares(self):
        original = self.create_activity(AccountType.Type.PERSONAL)
        shared = self.client.post(
            reverse("activity-share", args=[original["id"]]),
            data={},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(shared.status_code, 201, shared.content.decode())

        Activity.objects.get(id=original["id"]).delete()

        self.assertFalse(Activity.objects.filter(id=original["id"]).exists())
        self.assertFalse(Activity.objects.filter(id=shared.json()["id"]).exists())

    def test_shared_post_can_be_shared_again_with_its_own_share_count(self):
        original = self.create_activity(AccountType.Type.PERSONAL)
        first = self.client.post(
            reverse("activity-share", args=[original["id"]]),
            data={},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.PROFESSIONAL),
        )
        self.assertEqual(first.status_code, 201, first.content.decode())

        second = self.client.post(
            reverse("activity-share", args=[first.json()["id"]]),
            data={},
            content_type="application/json",
            **self.auth_headers(AccountType.Type.INSTITUTION),
        )
        self.assertEqual(second.status_code, 201, second.content.decode())
        self.assertEqual(second.json()["shared_from_id"], first.json()["id"])
        self.assertEqual(second.json()["share_count"], 1)

        response = self.client.get(
            reverse("activity-feed"),
            **self.auth_headers(AccountType.Type.PERSONAL),
        )
        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        first_item = next(x for x in results if x["id"] == first.json()["id"])
        second_item = next(x for x in results if x["id"] == second.json()["id"])

        self.assertEqual(second_item["shared_from"]["id"], first.json()["id"])
        self.assertEqual(first_item["share_count"], 1)
        self.assertEqual(first_item["shared_from"]["id"], original["id"])

    def test_profile_feed_does_not_mix_publishers(self):
        personal_post = self.create_activity(AccountType.Type.PERSONAL)
        professional_post = self.create_activity(
            AccountType.Type.PROFESSIONAL
        )
        professional_data = self.accounts[AccountType.Type.PROFESSIONAL]

        response = self.client.get(
            reverse(
                "account-activity-profile-feed",
                args=[
                    AccountType.Type.PROFESSIONAL,
                    professional_data["identity"].username,
                ],
            ),
            **self.auth_headers(AccountType.Type.PERSONAL),
        )
        self.assertEqual(response.status_code, 200, response.content.decode())
        result_ids = {item["id"] for item in response.json()["results"]}
        self.assertIn(professional_post["id"], result_ids)
        self.assertNotIn(personal_post["id"], result_ids)

    def test_central_save_account_isolation(self):
        personal = AccountType.Type.PERSONAL
        institution = AccountType.Type.INSTITUTION
        professional = AccountType.Type.PROFESSIONAL

        response = self.client.post(
            reverse("activity-create"),
            data={"activity_type": "status", "content": "Save test"},
            content_type="application/json",
            **self.auth_headers(personal),
        )
        self.assertEqual(response.status_code, 201)
        activity_id = response.json()["id"]

        url = reverse(
            "activity-save",
            kwargs={"activity_id": activity_id},
        )

        for account_type in (personal, institution, professional):
            headers = self.auth_headers(account_type)

            response = self.client.get(url, **headers)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["saved"])

            response = self.client.put(url, **headers)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["saved"])

            response = self.client.put(url, **headers)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["saved"])

            response = self.client.get(
                reverse("saved-activity-list"),
                **headers,
            )
            self.assertEqual(response.status_code, 200)
            data = response.json()

            self.assertEqual(data["page"], 1)
            self.assertFalse(data["has_more"])
            self.assertEqual(len(data["results"]), 1)
            self.assertEqual(
                data["results"][0]["id"],
                activity_id,
            )
            self.assertTrue(data["results"][0]["saved"])

        self.client.delete(
            url,
            **self.auth_headers(personal),
        )

        self.assertFalse(
            self.client.get(
                url,
                **self.auth_headers(personal),
            ).json()["saved"]
        )

        for account_type in (institution, professional):
            self.assertTrue(
                self.client.get(
                    url,
                    **self.auth_headers(account_type),
                ).json()["saved"]
            )

    def test_central_save_requires_authentication(self):
        response = self.client.get(
            reverse("saved-activity-list"),
        )
        self.assertIn(response.status_code, (401, 403))

    def test_central_saved_list_rejects_invalid_page(self):
        response = self.client.get(
            reverse("saved-activity-list"),
            {"page": "invalid"},
            **self.auth_headers(AccountType.Type.PERSONAL),
        )
        self.assertEqual(response.status_code, 400)




    def gallery_test_photo(self, account_type, privacy="public"):
        from gallery.models import GalleryMedia

        identity = self.accounts[account_type]["identity"]

        owner = AccountType.objects.get(
            identity=identity,
            account_type=account_type,
        )

        return GalleryMedia.objects.create(
            owner=owner,
            file="test/activity-gallery.jpg",
            caption="Activity Gallery Test",
            privacy=privacy,
        )

    def gallery_test_create(self, account_type, photo, endpoint="activity-create"):
        return self.client.post(
            reverse(endpoint),
            data={
                "activity_type": "status",
                "category": (
                    "education"
                    if account_type == AccountType.Type.INSTITUTION
                    else "personal"
                ),
                "content": "Gallery activity",
                "gallery_media_id": photo.pk,
            },
            content_type="application/json",
            **self.auth_headers(account_type),
        )

    def test_personal_gallery_public_photo_activity(self):
        account_type = AccountType.Type.PERSONAL
        photo = self.gallery_test_photo(account_type)

        response = self.gallery_test_create(account_type, photo)

        self.assertEqual(response.status_code, 201, response.content.decode())
        self.assertEqual(response.json()["gallery_photo"]["id"], photo.pk)

        activity = Activity.objects.get(pk=response.json()["id"])
        self.assertEqual(activity.gallery_media_id, photo.pk)

    def test_institution_gallery_public_photo_activity(self):
        account_type = AccountType.Type.INSTITUTION
        photo = self.gallery_test_photo(account_type)

        for endpoint in ("activity-create", "institution-activity-create"):
            with self.subTest(endpoint=endpoint):
                response = self.gallery_test_create(
                    account_type, photo, endpoint
                )

                self.assertEqual(
                    response.status_code, 201, response.content.decode()
                )
                self.assertEqual(
                    response.json()["gallery_photo"]["id"], photo.pk
                )

    def test_gallery_activity_rejects_private_photo(self):
        for account_type in (
            AccountType.Type.PERSONAL,
            AccountType.Type.INSTITUTION,
        ):
            with self.subTest(account_type=account_type):
                photo = self.gallery_test_photo(
                    account_type, privacy="private"
                )

                response = self.gallery_test_create(account_type, photo)

                self.assertEqual(response.status_code, 403)

    def test_gallery_activity_rejects_other_account_photo(self):
        personal = AccountType.Type.PERSONAL
        institution = AccountType.Type.INSTITUTION

        personal_photo = self.gallery_test_photo(personal)
        institution_photo = self.gallery_test_photo(institution)

        response = self.gallery_test_create(personal, institution_photo)
        self.assertEqual(response.status_code, 403)

        response = self.gallery_test_create(institution, personal_photo)
        self.assertEqual(response.status_code, 403)

    def test_gallery_activity_dynamic_privacy(self):
        from activity.views import _activity_gallery_photo

        account_type = AccountType.Type.PERSONAL
        photo = self.gallery_test_photo(account_type)

        response = self.gallery_test_create(account_type, photo)

        self.assertEqual(response.status_code, 201)

        activity = Activity.objects.get(pk=response.json()["id"])

        self.assertEqual(
            _activity_gallery_photo(activity)["id"],
            photo.pk,
        )

        photo.privacy = "private"
        photo.save()

        activity.refresh_from_db()

        self.assertIsNone(_activity_gallery_photo(activity))
        self.assertEqual(activity.gallery_media_id, photo.pk)

        photo.privacy = "public"
        photo.save()

        activity.refresh_from_db()

        self.assertEqual(
            _activity_gallery_photo(activity)["id"],
            photo.pk,
        )


class WorkspaceAppearanceIsolationTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="workspace-appearance@example.com",
            username="workspace_appearance",
            status=UserIdentity.Status.ACTIVE,
        )

        self.personal_workspace = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )
        self.institution_workspace = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.INSTITUTION,
            is_primary=False,
            is_active=True,
        )
        self.professional_workspace = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.PROFESSIONAL,
            is_primary=False,
            is_active=True,
        )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
            display_name="Workspace Appearance Personal",
            username="workspace_appearance_personal",
        )

        ActivityAppearance.objects.create(
            account_type=self.personal_workspace,
            personal_account=self.personal_account,
            background_color="#11AA11",
        )
        ActivityAppearance.objects.create(
            account_type=self.institution_workspace,
            background_color="#1122AA",
        )
        ActivityAppearance.objects.create(
            account_type=self.professional_workspace,
            background_color="#AA2211",
        )

        token = RefreshToken.for_user(self.identity).access_token
        self.auth_headers = {
            "HTTP_AUTHORIZATION": f"Bearer {token}",
        }
        self.url = reverse("activity-appearance")

    def get_appearance(self, workspace=None):
        headers = dict(self.auth_headers)
        if workspace:
            headers["HTTP_X_DEEPAFY_WORKSPACE"] = workspace
        return self.client.get(self.url, **headers)

    def test_primary_workspace_uses_personal_appearance_by_default(self):
        response = self.get_appearance()

        self.assertEqual(response.status_code, 200, response.content.decode())
        data = response.json()
        self.assertEqual(data["account_type"], "personal")
        self.assertEqual(data["background_color"], "#11AA11")
        self.assertEqual(
            data["account_type_id"],
            self.personal_workspace.id,
        )

    def test_institution_workspace_has_separate_appearance(self):
        response = self.get_appearance("institution")

        self.assertEqual(response.status_code, 200, response.content.decode())
        data = response.json()
        self.assertEqual(data["account_type"], "institution")
        self.assertEqual(data["background_color"], "#1122AA")
        self.assertEqual(
            data["account_type_id"],
            self.institution_workspace.id,
        )

    def test_professional_workspace_has_separate_appearance(self):
        response = self.get_appearance("professional")

        self.assertEqual(response.status_code, 200, response.content.decode())
        data = response.json()
        self.assertEqual(data["account_type"], "professional")
        self.assertEqual(data["background_color"], "#AA2211")
        self.assertEqual(
            data["account_type_id"],
            self.professional_workspace.id,
        )

    def test_invalid_workspace_is_rejected_without_fallback(self):
        response = self.get_appearance("company")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["detail"],
            "Selected workspace is not available.",
        )


class WorkspaceAppearanceUpdateIsolationTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="appearance-update@example.com",
            username="appearance_update",
            status=UserIdentity.Status.ACTIVE,
        )

        self.workspaces = {}
        for account_type in (
            AccountType.Type.PERSONAL,
            AccountType.Type.INSTITUTION,
            AccountType.Type.PROFESSIONAL,
        ):
            self.workspaces[account_type] = AccountType.objects.create(
                identity=self.identity,
                account_type=account_type,
                is_primary=(account_type == AccountType.Type.PERSONAL),
                is_active=True,
            )

            FeatureAccessControl.objects.create(
                feature_key="activity_background_color",
                feature_name="Activity Background Color",
                account_type=account_type,
                is_enabled=True,
                access_level="free",
            )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
            display_name="Appearance Update Personal",
            username="appearance_update_personal",
        )

        ActivityAppearance.objects.create(
            account_type=self.workspaces[AccountType.Type.PERSONAL],
            personal_account=self.personal_account,
            background_color="#11AA11",
        )
        ActivityAppearance.objects.create(
            account_type=self.workspaces[AccountType.Type.INSTITUTION],
            background_color="#1122AA",
        )
        ActivityAppearance.objects.create(
            account_type=self.workspaces[AccountType.Type.PROFESSIONAL],
            background_color="#AA2211",
        )

        token = RefreshToken.for_user(self.identity).access_token
        self.auth_headers = {
            "HTTP_AUTHORIZATION": f"Bearer {token}",
        }
        self.url = reverse("activity-background-color-update")

    def update_color(self, workspace, color):
        headers = dict(self.auth_headers)
        headers["HTTP_X_DEEPAFY_WORKSPACE"] = workspace
        return self.client.put(
            self.url,
            data={"background_color": color},
            content_type="application/json",
            **headers,
        )

    def test_background_color_update_is_isolated_per_workspace(self):
        response = self.update_color("institution", "#3344CC")
        self.assertEqual(response.status_code, 200, response.content.decode())

        personal = ActivityAppearance.objects.get(
            account_type=self.workspaces[AccountType.Type.PERSONAL]
        )
        institution = ActivityAppearance.objects.get(
            account_type=self.workspaces[AccountType.Type.INSTITUTION]
        )
        professional = ActivityAppearance.objects.get(
            account_type=self.workspaces[AccountType.Type.PROFESSIONAL]
        )

        self.assertEqual(personal.background_color, "#11AA11")
        self.assertEqual(institution.background_color, "#3344CC")
        self.assertEqual(professional.background_color, "#AA2211")

    def test_personal_background_color_update_preserves_other_workspaces(self):
        response = self.update_color("personal", "#55CC55")
        self.assertEqual(response.status_code, 200, response.content.decode())

        self.assertEqual(
            ActivityAppearance.objects.get(
                account_type=self.workspaces[AccountType.Type.PERSONAL]
            ).background_color,
            "#55CC55",
        )
        self.assertEqual(
            ActivityAppearance.objects.get(
                account_type=self.workspaces[AccountType.Type.INSTITUTION]
            ).background_color,
            "#1122AA",
        )
        self.assertEqual(
            ActivityAppearance.objects.get(
                account_type=self.workspaces[AccountType.Type.PROFESSIONAL]
            ).background_color,
            "#AA2211",
        )

    def test_invalid_workspace_cannot_update_background_color(self):
        headers = dict(self.auth_headers)
        headers["HTTP_X_DEEPAFY_WORKSPACE"] = "company"

        response = self.client.put(
            self.url,
            data={"background_color": "#FFFFFF"},
            content_type="application/json",
            **headers,
        )

        self.assertEqual(response.status_code, 403)


class WorkspaceWallpaperUpdateIsolationTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)

        media_override = override_settings(MEDIA_ROOT=self.media_dir.name)
        media_override.enable()
        self.addCleanup(media_override.disable)

        self.identity = UserIdentity.objects.create(
            email="wallpaper-update@example.com",
            username="wallpaper_update",
            status=UserIdentity.Status.ACTIVE,
        )

        self.workspaces = {}
        for account_type in (
            AccountType.Type.PERSONAL,
            AccountType.Type.INSTITUTION,
            AccountType.Type.PROFESSIONAL,
        ):
            workspace = AccountType.objects.create(
                identity=self.identity,
                account_type=account_type,
                is_primary=(account_type == AccountType.Type.PERSONAL),
                is_active=True,
            )
            self.workspaces[account_type] = workspace

            FeatureAccessControl.objects.create(
                feature_key="activity_wallpaper",
                feature_name="Activity Wallpaper",
                account_type=account_type,
                is_enabled=True,
                access_level="free",
            )

        self.appearances = {}
        for account_type, filename in (
            (AccountType.Type.PERSONAL, "personal-old.png"),
            (AccountType.Type.INSTITUTION, "institution-old.png"),
            (AccountType.Type.PROFESSIONAL, "professional-old.png"),
        ):
            appearance = ActivityAppearance.objects.create(
                account_type=self.workspaces[account_type],
            )
            appearance.wallpaper.save(
                filename,
                ContentFile(b"old-wallpaper-" + account_type.encode()),
                save=True,
            )
            self.appearances[account_type] = appearance

        token = RefreshToken.for_user(self.identity).access_token
        self.auth_headers = {
            "HTTP_AUTHORIZATION": f"Bearer {token}",
        }
        self.url = reverse("activity-wallpaper-update")

    def make_upload(self):
        image_buffer = BytesIO()
        Image.new("RGB", (160, 120), (30, 100, 180)).save(
            image_buffer,
            format="PNG",
        )
        return SimpleUploadedFile(
            "new-wallpaper.png",
            image_buffer.getvalue(),
            content_type="image/png",
        )

    def upload_wallpaper(self, workspace):
        headers = dict(self.auth_headers)
        headers["HTTP_X_DEEPAFY_WORKSPACE"] = workspace
        return self.client.post(
            self.url,
            data={"wallpaper": self.make_upload()},
            **headers,
        )

    def test_wallpaper_update_is_isolated_per_workspace(self):
        old_names = {
            key: appearance.wallpaper.name
            for key, appearance in self.appearances.items()
        }
        storage = self.appearances[
            AccountType.Type.PERSONAL
        ].wallpaper.storage

        response = self.upload_wallpaper("institution")
        self.assertEqual(response.status_code, 200, response.content.decode())

        for account_type in (
            AccountType.Type.PERSONAL,
            AccountType.Type.PROFESSIONAL,
        ):
            appearance = ActivityAppearance.objects.get(
                account_type=self.workspaces[account_type]
            )
            self.assertEqual(appearance.wallpaper.name, old_names[account_type])
            self.assertTrue(storage.exists(old_names[account_type]))

        institution = ActivityAppearance.objects.get(
            account_type=self.workspaces[AccountType.Type.INSTITUTION]
        )
        self.assertNotEqual(
            institution.wallpaper.name,
            old_names[AccountType.Type.INSTITUTION],
        )
        self.assertFalse(
            storage.exists(old_names[AccountType.Type.INSTITUTION])
        )
        self.assertTrue(storage.exists(institution.wallpaper.name))
        self.assertEqual(response.json()["account_type"], "institution")

    def test_invalid_workspace_cannot_update_wallpaper(self):
        old_names = {
            key: appearance.wallpaper.name
            for key, appearance in self.appearances.items()
        }

        response = self.upload_wallpaper("company")
        self.assertEqual(response.status_code, 403)

        for account_type, old_name in old_names.items():
            appearance = ActivityAppearance.objects.get(
                account_type=self.workspaces[account_type]
            )
            self.assertEqual(appearance.wallpaper.name, old_name)
            self.assertTrue(appearance.wallpaper.storage.exists(old_name))


class ActivityPartAPITests(TestCase):
    setUp = ActivityCentralEngineAPITests.setUp
    auth_headers = ActivityCentralEngineAPITests.auth_headers
    create_activity = ActivityCentralEngineAPITests.create_activity

    def create_part(self, activity_id, account_type, **data):
        payload = {
            "title": "Part Title",
            "content": "Part Content",
        }
        payload.update(data)

        return self.client.post(
            reverse(
                "activity-part-list-create",
                args=[activity_id],
            ),
            data=payload,
            content_type="application/json",
            **self.auth_headers(account_type),
        )

    def update_part(self, activity_id, part_id, account_type, **data):
        return self.client.patch(
            reverse(
                "activity-part-detail",
                args=[activity_id, part_id],
            ),
            data=data,
            content_type="application/json",
            **self.auth_headers(account_type),
        )

    def test_personal_account_can_create_part(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)

        response = self.create_part(
            activity["id"],
            account_type,
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["activity_id"], activity["id"])
        self.assertEqual(response.json()["position"], 1)
        self.assertEqual(response.json()["status"], "draft")

    def test_institution_account_can_create_part(self):
        account_type = AccountType.Type.INSTITUTION
        activity = self.create_activity(account_type)

        response = self.create_part(
            activity["id"],
            account_type,
        )

        self.assertEqual(response.status_code, 201)

    def test_multiple_parts_do_not_create_new_activity(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)

        first = self.create_part(activity["id"], account_type)
        second = self.create_part(activity["id"], account_type)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)

        self.assertEqual(first.json()["position"], 1)
        self.assertEqual(second.json()["position"], 2)

        self.assertEqual(Activity.objects.count(), 1)

    def test_owner_can_edit_part(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)
        part = self.create_part(activity["id"], account_type).json()

        response = self.update_part(
            activity["id"],
            part["id"],
            account_type,
            title="Updated Part",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["title"], "Updated Part")

    def test_owner_can_publish_part(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)
        part = self.create_part(activity["id"], account_type).json()

        response = self.update_part(
            activity["id"],
            part["id"],
            account_type,
            status="published",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "published")
        self.assertIsNotNone(response.json()["published_at"])

    def test_owner_can_schedule_part(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)
        part = self.create_part(activity["id"], account_type).json()

        scheduled_at = timezone.now() + timedelta(days=2)

        response = self.update_part(
            activity["id"],
            part["id"],
            account_type,
            status="scheduled",
            scheduled_at=scheduled_at.isoformat(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "scheduled")
        self.assertIsNotNone(response.json()["scheduled_at"])
        self.assertIsNone(response.json()["published_at"])

    def test_schedule_requires_future_date(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)
        part = self.create_part(activity["id"], account_type).json()

        response = self.update_part(
            activity["id"],
            part["id"],
            account_type,
            status="scheduled",
            scheduled_at=timezone.now().isoformat(),
        )

        self.assertEqual(response.status_code, 400)

    def test_other_account_cannot_edit_part(self):
        owner = AccountType.Type.PERSONAL
        other = AccountType.Type.INSTITUTION

        activity = self.create_activity(owner)
        part = self.create_part(activity["id"], owner).json()

        response = self.update_part(
            activity["id"],
            part["id"],
            other,
            title="Unauthorized Edit",
        )

        self.assertEqual(response.status_code, 404)

    def test_reader_only_sees_published_parts(self):
        owner = AccountType.Type.PERSONAL
        reader = AccountType.Type.INSTITUTION

        activity = self.create_activity(owner)

        self.create_part(
            activity["id"],
            owner,
            title="Draft",
        )

        published = self.create_part(
            activity["id"],
            owner,
            title="Published",
            status="published",
        )

        response = self.client.get(
            reverse(
                "activity-part-list-create",
                args=[activity["id"]],
            ),
            **self.auth_headers(reader),
        )

        self.assertEqual(response.status_code, 200)

        results = response.json()["results"]

        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0]["id"],
            published.json()["id"],
        )

    def test_owner_can_reorder_parts(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)

        first = self.create_part(
            activity["id"],
            account_type,
        ).json()

        second = self.create_part(
            activity["id"],
            account_type,
        ).json()

        response = self.client.post(
            reverse(
                "activity-part-reorder",
                args=[activity["id"]],
            ),
            data={
                "part_ids": [
                    second["id"],
                    first["id"],
                ],
            },
            content_type="application/json",
            **self.auth_headers(account_type),
        )

        self.assertEqual(response.status_code, 200)

        response = self.client.get(
            reverse(
                "activity-part-list-create",
                args=[activity["id"]],
            ),
            **self.auth_headers(account_type),
        )

        results = response.json()["results"]

        self.assertEqual(
            [item["id"] for item in results],
            [second["id"], first["id"]],
        )

    def test_owner_can_delete_part_without_deleting_activity(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)
        part = self.create_part(activity["id"], account_type).json()

        response = self.client.delete(
            reverse(
                "activity-part-detail",
                args=[activity["id"], part["id"]],
            ),
            **self.auth_headers(account_type),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            Activity.objects.filter(id=activity["id"]).exists()
        )

    def test_part_rejects_empty_title(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)

        response = self.create_part(
            activity["id"],
            account_type,
            title="",
        )

        self.assertEqual(response.status_code, 400)


class ActivityPublishingAPITests(TestCase):
    setUp = ActivityCentralEngineAPITests.setUp
    auth_headers = ActivityCentralEngineAPITests.auth_headers
    create_activity = ActivityCentralEngineAPITests.create_activity

    def publishing_url(self, activity_id):
        return f"/api/activity/{activity_id}/publishing/"

    def patch_publishing(self, account_type, activity_id, data):
        return self.client.patch(
            self.publishing_url(activity_id),
            data=data,
            content_type="application/json",
            **self.auth_headers(account_type),
        )

    def future_time(self, days=2):
        from datetime import timedelta
        from django.utils import timezone

        return (timezone.now() + timedelta(days=days)).isoformat()

    def test_schedule_activity(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)

        response = self.patch_publishing(
            account_type,
            activity["id"],
            {"scheduled_at": self.future_time()},
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(response.json()["is_published"])
        self.assertIsNotNone(response.json()["scheduled_at"])

    def test_publish_now(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)

        self.patch_publishing(
            account_type,
            activity["id"],
            {"scheduled_at": self.future_time()},
        )

        response = self.patch_publishing(
            account_type,
            activity["id"],
            {"is_published": True},
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["is_published"])
        self.assertIsNone(response.json()["scheduled_at"])
        self.assertIsNotNone(response.json()["published_at"])

    def test_edit_schedule(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)

        self.patch_publishing(
            account_type,
            activity["id"],
            {"scheduled_at": self.future_time(2)},
        )

        response = self.patch_publishing(
            account_type,
            activity["id"],
            {"scheduled_at": self.future_time(5)},
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(response.json()["is_published"])
        self.assertIsNotNone(response.json()["scheduled_at"])

    def test_cancel_schedule(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)

        self.patch_publishing(
            account_type,
            activity["id"],
            {"scheduled_at": self.future_time()},
        )

        response = self.patch_publishing(
            account_type,
            activity["id"],
            {"is_published": False},
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(response.json()["is_published"])
        self.assertIsNone(response.json()["scheduled_at"])

    def test_other_account_cannot_update(self):
        personal = AccountType.Type.PERSONAL
        professional = AccountType.Type.PROFESSIONAL
        activity = self.create_activity(personal)

        response = self.patch_publishing(
            professional,
            activity["id"],
            {"is_published": False},
        )

        self.assertEqual(response.status_code, 404)

    def test_authentication_required(self):
        activity = self.create_activity(AccountType.Type.PERSONAL)

        response = self.client.patch(
            self.publishing_url(activity["id"]),
            data={"is_published": False},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 401)

    def test_past_schedule_rejected(self):
        from datetime import timedelta
        from django.utils import timezone

        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)
        past = (timezone.now() - timedelta(days=1)).isoformat()

        response = self.patch_publishing(
            account_type,
            activity["id"],
            {"scheduled_at": past},
        )

        self.assertEqual(response.status_code, 400)

    def test_post_method_rejected(self):
        account_type = AccountType.Type.PERSONAL
        activity = self.create_activity(account_type)

        response = self.client.post(
            self.publishing_url(activity["id"]),
            data={"is_published": False},
            content_type="application/json",
            **self.auth_headers(account_type),
        )

        self.assertEqual(response.status_code, 405)
