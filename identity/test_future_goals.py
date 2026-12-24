import json

from django.test import TestCase
from rest_framework_simplejwt.tokens import RefreshToken

from .models import (
    UserIdentity,
    PersonalAccount,
    PersonalFutureGoal,
)


class PersonalFutureGoalAPITests(TestCase):

    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="future-goal@example.com",
        )

        self.account = PersonalAccount.objects.create(
            identity=self.identity,
            username="futuregoalowner",
        )

        refresh = RefreshToken.for_user(self.identity)

        self.headers = {
            "HTTP_AUTHORIZATION": f"Bearer {refresh.access_token}",
        }

        self.other_identity = UserIdentity.objects.create(
            email="other-goal@example.com",
        )

        self.other_account = PersonalAccount.objects.create(
            identity=self.other_identity,
            username="othergoalowner",
        )

        refresh = RefreshToken.for_user(self.other_identity)

        self.other_headers = {
            "HTTP_AUTHORIZATION": f"Bearer {refresh.access_token}",
        }

        self.list_url = (
            f"/api/identity/personal-accounts/"
            f"{self.account.id}/future-goals/"
        )

    def create_goal(self):
        return PersonalFutureGoal.objects.create(
            personal_account=self.account,
            title="Build Deepafy",
            description="Build a global marketplace",
            target_date="2030-12-31",
            display_order=0,
        )

    def test_create_future_goal(self):
        response = self.client.post(
            self.list_url,
            data=json.dumps({
                "title": "Build Deepafy",
                "description": "Build a global marketplace",
                "target_date": "2030-12-31",
                "display_order": 0,
            }),
            content_type="application/json",
            **self.headers,
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            PersonalFutureGoal.objects.filter(
                personal_account=self.account
            ).count(),
            1,
        )

    def test_list_own_future_goals(self):
        self.create_goal()

        response = self.client.get(
            self.list_url,
            **self.headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["results"]), 1)

    def test_update_future_goal(self):
        goal = self.create_goal()

        response = self.client.patch(
            f"{self.list_url}{goal.id}/",
            data=json.dumps({
                "title": "Launch Deepafy Globally",
            }),
            content_type="application/json",
            **self.headers,
        )

        self.assertEqual(response.status_code, 200)

        goal.refresh_from_db()

        self.assertEqual(
            goal.title,
            "Launch Deepafy Globally",
        )

    def test_delete_future_goal(self):
        goal = self.create_goal()

        response = self.client.delete(
            f"{self.list_url}{goal.id}/",
            **self.headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            PersonalFutureGoal.objects.filter(
                id=goal.id
            ).exists()
        )

    def test_public_future_goals(self):
        self.create_goal()

        response = self.client.get(
            "/api/identity/personal-accounts/"
            "username/futuregoalowner/future-goals/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["results"]), 1)

    def test_unauthenticated_create(self):
        response = self.client.post(
            self.list_url,
            data=json.dumps({
                "title": "Unauthorized Goal",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 401)

    def test_other_user_cannot_create_goal(self):
        response = self.client.post(
            self.list_url,
            data=json.dumps({
                "title": "Unauthorized Goal",
            }),
            content_type="application/json",
            **self.other_headers,
        )

        self.assertEqual(response.status_code, 403)

    def test_other_user_cannot_update_goal(self):
        goal = self.create_goal()

        response = self.client.patch(
            f"{self.list_url}{goal.id}/",
            data=json.dumps({
                "title": "Unauthorized Update",
            }),
            content_type="application/json",
            **self.other_headers,
        )

        self.assertEqual(response.status_code, 403)

    def test_other_user_cannot_delete_goal(self):
        goal = self.create_goal()

        response = self.client.delete(
            f"{self.list_url}{goal.id}/",
            **self.other_headers,
        )

        self.assertEqual(response.status_code, 403)

    def test_empty_title_validation(self):
        response = self.client.post(
            self.list_url,
            data=json.dumps({
                "title": "",
            }),
            content_type="application/json",
            **self.headers,
        )

        self.assertEqual(response.status_code, 400)

    def test_invalid_date_validation(self):
        response = self.client.post(
            self.list_url,
            data=json.dumps({
                "title": "Build Deepafy",
                "target_date": "invalid-date",
            }),
            content_type="application/json",
            **self.headers,
        )

        self.assertEqual(response.status_code, 400)
