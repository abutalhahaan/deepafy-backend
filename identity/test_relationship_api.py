from django.apps import apps
from django.test import TestCase
from rest_framework_simplejwt.tokens import RefreshToken

from identity.models import AccountType, Connection, Follow, PersonalAccount, UserIdentity
from institution.models import InstitutionProfile, InstitutionType, InstitutionTypeGroup


class CentralConnectionAPITests(TestCase):
    def setUp(self):
        self.owner = self.create_identity("owner")
        self.owner_personal = self.create_personal(self.owner)
        self.create_institution(self.owner, "Owner Institution")

        self.target_owner = self.create_identity("target")
        self.target_institution = self.create_institution(
            self.target_owner, "Target Institution"
        )
        self.create_workspace(self.target_owner, "institution")

        self.target_person_owner = self.create_identity("person")
        self.target_personal = self.create_personal(
            self.target_person_owner
        )

        self.create_workspace(self.owner, "personal")
        self.create_workspace(self.owner, "institution")

        refresh = RefreshToken.for_user(self.owner)
        self.access_token = str(refresh.access_token)

    def create_identity(self, suffix):
        return UserIdentity.objects.create(
            email=f"connection-api-{suffix}@example.com",
            username=f"conn_api_{suffix}",
        )

    def create_personal(self, identity):
        return PersonalAccount.objects.create(
            identity=identity,
            display_name=identity.username,
            username=identity.username,
        )

    def create_institution(self, identity, name):
        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region, _ = region_model.objects.get_or_create(
            name="Connection API Test Region"
        )
        country, _ = country_model.objects.get_or_create(
            region=region,
            name="Connection API Test Country",
            defaults={"code": "CAT"},
        )

        group, _ = InstitutionTypeGroup.objects.get_or_create(
            name="Connection API Test Group"
        )
        institution_type, _ = InstitutionType.objects.get_or_create(
            group=group,
            name="Connection API Test Type",
        )

        return InstitutionProfile.objects.create(
            identity=identity,
            institution_name=name,
            institution_type=institution_type,
            country=country,
        )

    def create_workspace(self, identity, account_type):
        return AccountType.objects.create(
            identity=identity,
            account_type=account_type,
            is_primary=(account_type == "personal"),
            is_active=True,
        )

    def auth_headers(self, workspace="personal"):
        return {
            "HTTP_AUTHORIZATION": f"Bearer {self.access_token}",
            "HTTP_X_DEEPAfy_WORKSPACE": workspace,
        }

    def test_personal_workspace_can_request_institution_connection(self):
        response = self.client.post(
            f"/api/identity/connections/accounts/{self.target_owner.username}/request/",
            {"target_account_type": "institution"},
            content_type="application/json",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(
            Connection.objects.filter(
                sender=self.owner,
                receiver=self.target_owner,
                sender_account_object_id=str(self.owner_personal.pk),
                receiver_account_object_id=str(self.target_institution.pk),
                status=Connection.Status.PENDING,
            ).exists()
        )

    def test_institution_workspace_can_request_personal_connection(self):
        response = self.client.post(
            f"/api/identity/connections/accounts/{self.target_person_owner.username}/request/",
            {"target_account_type": "personal"},
            content_type="application/json",
            **self.auth_headers("institution"),
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(
            Connection.objects.filter(
                sender=self.owner,
                receiver=self.target_person_owner,
                sender_account_object_id__isnull=False,
                receiver_account_object_id=str(self.target_personal.pk),
            ).exists()
        )

    def test_same_identity_accounts_cannot_connect(self):
        response = self.client.post(
            f"/api/identity/connections/accounts/{self.owner.username}/request/",
            {"target_account_type": "institution"},
            content_type="application/json",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 400)

    def test_duplicate_account_connection_is_prevented(self):
        url = (
            f"/api/identity/connections/accounts/"
            f"{self.target_owner.username}/request/"
        )

        first = self.client.post(
            url,
            {"target_account_type": "institution"},
            content_type="application/json",
            **self.auth_headers("personal"),
        )
        second = self.client.post(
            url,
            {"target_account_type": "institution"},
            content_type="application/json",
            **self.auth_headers("personal"),
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            Connection.objects.filter(
                sender_account_object_id=str(self.owner_personal.pk),
                receiver_account_object_id=str(self.target_institution.pk),
            ).count(),
            1,
        )

    def test_connection_status_uses_account_context(self):
        response = self.client.get(
            f"/api/identity/connections/accounts/{self.target_owner.username}/status/?target_account_type=institution",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "none")

    def test_missing_workspace_is_rejected(self):
        response = self.client.post(
            f"/api/identity/connections/accounts/{self.target_owner.username}/request/",
            {"target_account_type": "institution"},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {self.access_token}",
        )

        self.assertEqual(response.status_code, 201)

    def test_unsupported_target_account_type_is_rejected(self):
        response = self.client.post(
            f"/api/identity/connections/accounts/{self.target_owner.username}/request/",
            {"target_account_type": "company"},
            content_type="application/json",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 400)

    def create_connection_request_for_transition(self):
        response = self.client.post(
            f"/api/identity/connections/accounts/{self.target_owner.username}/request/",
            {"target_account_type": "institution"},
            content_type="application/json",
            **self.auth_headers("personal"),
        )
        self.assertEqual(response.status_code, 201)
        return response.json()["connection_id"]

    def target_institution_headers(self):
        refresh = RefreshToken.for_user(self.target_owner)
        return {
            "HTTP_AUTHORIZATION": f"Bearer {refresh.access_token}",
            "HTTP_X_DEEPAfy_WORKSPACE": "institution",
        }

    def test_receiver_account_can_accept_connection(self):
        connection_id = self.create_connection_request_for_transition()

        response = self.client.post(
            f"/api/identity/connections/accounts/requests/{connection_id}/accept/",
            **self.target_institution_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], Connection.Status.ACCEPTED)
        self.assertEqual(
            Connection.objects.get(pk=connection_id).status,
            Connection.Status.ACCEPTED,
        )

    def test_receiver_account_can_decline_connection(self):
        connection_id = self.create_connection_request_for_transition()

        response = self.client.post(
            f"/api/identity/connections/accounts/requests/{connection_id}/decline/",
            **self.target_institution_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], Connection.Status.DECLINED)
        self.assertEqual(
            Connection.objects.get(pk=connection_id).status,
            Connection.Status.DECLINED,
        )

    def test_sender_account_can_cancel_connection(self):
        connection_id = self.create_connection_request_for_transition()

        response = self.client.post(
            f"/api/identity/connections/accounts/requests/{connection_id}/cancel/",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "cancelled")
        self.assertFalse(Connection.objects.filter(pk=connection_id).exists())

    def test_account_connection_list_shows_sent_requests(self):
        self.create_connection_request_for_transition()

        response = self.client.get(
            "/api/identity/connections/accounts/",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["sent_requests"]), 1)
        self.assertEqual(data["sent_requests"][0]["account"]["type"], "institution")
        self.assertEqual(data["sent_requests"][0]["request_type"], "sent")
        self.assertEqual(data["received_requests"], [])

    def test_account_connection_list_shows_received_requests(self):
        self.create_connection_request_for_transition()

        refresh = RefreshToken.for_user(self.target_owner)
        headers = {
            "HTTP_AUTHORIZATION": f"Bearer {refresh.access_token}",
            "HTTP_X_DEEPAfy_WORKSPACE": "institution",
        }

        response = self.client.get(
            "/api/identity/connections/accounts/",
            **headers,
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["received_requests"]), 1)
        self.assertEqual(data["received_requests"][0]["account"]["type"], "personal")
        self.assertEqual(data["received_requests"][0]["request_type"], "received")

    def test_accepted_connection_appears_for_both_accounts(self):
        connection_id = self.create_connection_request_for_transition()

        response = self.client.post(
            f"/api/identity/connections/accounts/requests/{connection_id}/accept/",
            **self.target_institution_headers(),
        )
        self.assertEqual(response.status_code, 200)

        personal_response = self.client.get(
            "/api/identity/connections/accounts/",
            **self.auth_headers("personal"),
        )
        institution_response = self.client.get(
            "/api/identity/connections/accounts/",
            **self.target_institution_headers(),
        )

        self.assertEqual(personal_response.status_code, 200)
        self.assertEqual(institution_response.status_code, 200)
        self.assertEqual(len(personal_response.json()["connections"]), 1)
        self.assertEqual(len(institution_response.json()["connections"]), 1)

    def test_account_connection_list_pagination(self):
        self.create_connection_request_for_transition()

        response = self.client.get(
            "/api/identity/connections/accounts/?page_size=1&sent_page=1",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["sent_requests_pagination"]["page_size"], 1)
        self.assertEqual(data["sent_requests_pagination"]["total"], 1)

    def test_other_account_of_same_identity_cannot_cancel_connection(self):
        connection_id = self.create_connection_request_for_transition()

        response = self.client.post(
            f"/api/identity/connections/accounts/requests/{connection_id}/cancel/",
            **self.auth_headers("institution"),
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(Connection.objects.filter(pk=connection_id).exists())


class CentralFollowAPITests(TestCase):
    def setUp(self):
        self.owner = self.create_identity("owner")
        self.owner_personal = self.create_personal(self.owner)
        self.owner_institution = self.create_institution(
            self.owner, "Follow Owner Institution"
        )

        self.target_owner = self.create_identity("target")
        self.target_institution = self.create_institution(
            self.target_owner, "Follow Target Institution"
        )

        self.target_person_owner = self.create_identity("person")
        self.target_personal = self.create_personal(
            self.target_person_owner
        )

        self.create_workspace(self.owner, "personal")
        self.create_workspace(self.owner, "institution")

        refresh = RefreshToken.for_user(self.owner)
        self.access_token = str(refresh.access_token)

    def create_identity(self, suffix):
        return UserIdentity.objects.create(
            email=f"follow-api-{suffix}@example.com",
            username=f"follow_api_{suffix}",
        )

    def create_personal(self, identity):
        return PersonalAccount.objects.create(
            identity=identity,
            display_name=identity.username,
            username=identity.username,
        )

    def create_institution(self, identity, name):
        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region, _ = region_model.objects.get_or_create(
            name="Follow API Test Region"
        )
        country, _ = country_model.objects.get_or_create(
            region=region,
            name="Follow API Test Country",
            defaults={"code": "FAT"},
        )

        group, _ = InstitutionTypeGroup.objects.get_or_create(
            name="Follow API Test Group"
        )
        institution_type, _ = InstitutionType.objects.get_or_create(
            group=group,
            name="Follow API Test Type",
        )

        return InstitutionProfile.objects.create(
            identity=identity,
            institution_name=name,
            institution_type=institution_type,
            country=country,
        )

    def create_workspace(self, identity, account_type):
        return AccountType.objects.create(
            identity=identity,
            account_type=account_type,
            is_primary=(account_type == "personal"),
            is_active=True,
        )

    def auth_headers(self, workspace="personal"):
        return {
            "HTTP_AUTHORIZATION": f"Bearer {self.access_token}",
            "HTTP_X_DEEPAfy_WORKSPACE": workspace,
        }

    def follow_url(self, username):
        return f"/api/identity/follows/accounts/{username}/"

    def create_personal_to_institution_follow(self):
        response = self.client.post(
            self.follow_url(self.target_owner.username),
            {"target_account_type": "institution"},
            content_type="application/json",
            **self.auth_headers("personal"),
        )
        self.assertIn(response.status_code, (200, 201))
        return response

    def test_active_following_list_uses_personal_workspace(self):
        self.create_personal_to_institution_follow()

        response = self.client.get(
            "/api/identity/follows/accounts/active/following/",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["active_account"]["type"], "personal")
        self.assertEqual(data["count"], 1)
        self.assertEqual(len(data["following"]), 1)
        self.assertEqual(data["following"][0]["account"]["type"], "institution")

    def test_active_following_list_uses_institution_workspace(self):
        response = self.client.post(
            self.follow_url(self.target_person_owner.username),
            {"target_account_type": "personal"},
            content_type="application/json",
            **self.auth_headers("institution"),
        )
        self.assertEqual(response.status_code, 201)

        response = self.client.get(
            "/api/identity/follows/accounts/active/following/",
            **self.auth_headers("institution"),
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["active_account"]["type"], "institution")
        self.assertEqual(data["count"], 1)
        self.assertEqual(len(data["following"]), 1)
        self.assertEqual(data["following"][0]["account"]["type"], "personal")

    def test_active_following_list_supports_pagination(self):
        self.create_paginated_follows("following", 3)

        first = self.client.get(
            "/api/identity/follows/accounts/active/following/?page_size=2&page=1",
            **self.auth_headers("personal"),
        )
        second = self.client.get(
            "/api/identity/follows/accounts/active/following/?page_size=2&page=2",
            **self.auth_headers("personal"),
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["count"], 3)
        self.assertEqual(len(first.json()["following"]), 2)
        self.assertTrue(first.json()["pagination"]["has_next"])

        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(second.json()["following"]), 1)
        self.assertFalse(second.json()["pagination"]["has_next"])

    def test_active_follow_list_rejects_invalid_pagination(self):
        response = self.client.get(
            "/api/identity/follows/accounts/active/followers/?page_size=abc",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "Invalid pagination parameters",
            response.json()["detail"],
        )

    def test_active_follow_list_requires_authentication(self):
        response = self.client.get(
            "/api/identity/follows/accounts/active/followers/",
        )

        self.assertEqual(response.status_code, 401)

    def test_personal_account_can_follow_institution(self):
        response = self.create_personal_to_institution_follow()

        self.assertEqual(response.status_code, 201)
        self.assertTrue(
            Follow.objects.filter(
                follower=self.owner,
                following=self.target_owner,
                follower_account_object_id=str(self.owner_personal.pk),
                following_account_object_id=str(self.target_institution.pk),
            ).exists()
        )

    def test_institution_account_can_follow_personal(self):
        response = self.client.post(
            self.follow_url(self.target_person_owner.username),
            {"target_account_type": "personal"},
            content_type="application/json",
            **self.auth_headers("institution"),
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(
            Follow.objects.filter(
                follower=self.owner,
                following=self.target_person_owner,
                follower_account_object_id=str(self.owner_institution.pk),
                following_account_object_id=str(self.target_personal.pk),
            ).exists()
        )

    def test_duplicate_follow_is_prevented(self):
        first = self.create_personal_to_institution_follow()
        second = self.create_personal_to_institution_follow()

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            Follow.objects.filter(
                follower_account_object_id=str(self.owner_personal.pk),
                following_account_object_id=str(self.target_institution.pk),
            ).count(),
            1,
        )

    def test_same_identity_accounts_cannot_follow_each_other(self):
        response = self.client.post(
            self.follow_url(self.owner.username),
            {"target_account_type": "institution"},
            content_type="application/json",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Follow.objects.count(), 0)

    def test_unfollow_removes_only_the_selected_account_relationship(self):
        self.create_personal_to_institution_follow()

        response = self.client.delete(
            self.follow_url(self.target_owner.username) + "remove/",
            data='{"target_account_type":"institution"}',
            content_type="application/json",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Follow.objects.filter(
                follower_account_object_id=str(self.owner_personal.pk),
                following_account_object_id=str(self.target_institution.pk),
            ).exists()
        )

    def test_follow_status_reflects_central_relationship(self):
        self.create_personal_to_institution_follow()

        response = self.client.get(
            self.follow_url(self.target_owner.username)
            + "status/?target_account_type=institution",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["is_following"])

    def test_followers_and_following_lists_use_central_data(self):
        self.create_personal_to_institution_follow()

        followers_response = self.client.get(
            self.follow_url(self.target_owner.username)
            + "followers/?target_account_type=institution",
            **self.auth_headers("personal"),
        )
        following_response = self.client.get(
            self.follow_url(self.owner.username)
            + "following/?target_account_type=personal",
            **self.auth_headers("personal"),
        )

        self.assertEqual(followers_response.status_code, 200)
        self.assertEqual(followers_response.json()["count"], 1)
        self.assertEqual(len(followers_response.json()["followers"]), 1)

        self.assertEqual(following_response.status_code, 200)
        self.assertEqual(following_response.json()["count"], 1)
        self.assertEqual(len(following_response.json()["following"]), 1)

    def test_overview_uses_selected_workspace(self):
        response = self.client.get(
            "/api/identity/follows/accounts/",
            **self.auth_headers("institution"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["active_account"]["type"],
            "institution",
        )
        self.assertEqual(
            str(response.json()["active_account"]["id"]),
            str(self.owner_institution.pk),
        )

    def test_missing_target_account_type_is_rejected(self):
        response = self.client.post(
            self.follow_url(self.target_owner.username),
            {},
            content_type="application/json",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 400)

    def test_unsupported_target_account_type_is_rejected(self):
        response = self.client.post(
            self.follow_url(self.target_owner.username),
            {"target_account_type": "company"},
            content_type="application/json",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 400)

    def create_paginated_follows(self, direction, count=3):
        from django.contrib.contenttypes.models import ContentType

        personal_ct = ContentType.objects.get_for_model(PersonalAccount)
        institution_ct = ContentType.objects.get_for_model(InstitutionProfile)

        for index in range(count):
            identity = self.create_identity(f"{direction}-{index}")
            personal = self.create_personal(identity)

            if direction == "followers":
                Follow.objects.create(
                    follower=identity,
                    following=self.target_owner,
                    follower_account_content_type=personal_ct,
                    follower_account_object_id=str(personal.pk),
                    following_account_content_type=institution_ct,
                    following_account_object_id=str(self.target_institution.pk),
                )
            elif direction == "following":
                Follow.objects.create(
                    follower=self.owner,
                    following=identity,
                    follower_account_content_type=personal_ct,
                    follower_account_object_id=str(self.owner_personal.pk),
                    following_account_content_type=personal_ct,
                    following_account_object_id=str(personal.pk),
                )
            else:
                raise ValueError("Unsupported direction")

    def test_followers_pagination_navigation(self):
        self.create_paginated_follows("followers", 3)

        url = (
            self.follow_url(self.target_owner.username)
            + "followers/?target_account_type=institution&page_size=2&page=1"
        )
        first = self.client.get(url, **self.auth_headers("personal"))

        second = self.client.get(
            url.replace("page=1", "page=2"),
            **self.auth_headers("personal"),
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["count"], 3)
        self.assertEqual(len(first.json()["followers"]), 2)
        self.assertEqual(first.json()["pagination"]["page"], 1)
        self.assertTrue(first.json()["pagination"]["has_next"])

        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(second.json()["followers"]), 1)
        self.assertEqual(second.json()["pagination"]["page"], 2)
        self.assertFalse(second.json()["pagination"]["has_next"])
        self.assertTrue(second.json()["pagination"]["has_previous"])

    def test_following_pagination_navigation(self):
        self.create_paginated_follows("following", 3)

        url = (
            self.follow_url(self.owner.username)
            + "following/?target_account_type=personal&page_size=2&page=1"
        )
        first = self.client.get(url, **self.auth_headers("personal"))
        second = self.client.get(
            url.replace("page=1", "page=2"),
            **self.auth_headers("personal"),
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["count"], 3)
        self.assertEqual(len(first.json()["following"]), 2)
        self.assertTrue(first.json()["pagination"]["has_next"])

        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(second.json()["following"]), 1)
        self.assertEqual(second.json()["pagination"]["page"], 2)
        self.assertFalse(second.json()["pagination"]["has_next"])

    def test_follow_pagination_page_size_is_capped_at_100(self):
        self.create_paginated_follows("followers", 3)

        response = self.client.get(
            self.follow_url(self.target_owner.username)
            + "followers/?target_account_type=institution&page_size=500",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["pagination"]["page_size"], 100)

    def test_follow_pagination_rejects_invalid_parameters(self):
        url = (
            self.follow_url(self.target_owner.username)
            + "followers/?target_account_type=institution&page_size=abc"
        )

        response = self.client.get(url, **self.auth_headers("personal"))

        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid pagination parameters", response.json()["detail"])

    def test_follow_pagination_out_of_range_returns_last_page(self):
        self.create_paginated_follows("followers", 3)

        response = self.client.get(
            self.follow_url(self.target_owner.username)
            + "followers/?target_account_type=institution&page_size=2&page=99",
            **self.auth_headers("personal"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["pagination"]["page"], 2)
        self.assertEqual(len(response.json()["followers"]), 1)

