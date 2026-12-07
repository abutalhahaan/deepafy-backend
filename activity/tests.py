from django.test import TestCase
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
from .models import Activity, ActivityLike, ActivityComment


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
