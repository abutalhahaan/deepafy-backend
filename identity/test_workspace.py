import json

from django.test import TestCase
from rest_framework_simplejwt.tokens import RefreshToken

from .models import AccountType, UserIdentity


class WorkspaceContextAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="workspace-owner@example.com",
            username="workspace_owner",
        )

        self.other_identity = UserIdentity.objects.create(
            email="workspace-other@example.com",
            username="workspace_other",
        )

        self.personal = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )

        self.professional = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.PROFESSIONAL,
            is_primary=False,
            is_active=True,
        )

        self.inactive = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.INSTITUTION,
            is_primary=False,
            is_active=False,
        )

        AccountType.objects.create(
            identity=self.other_identity,
            account_type=AccountType.Type.COMPANY,
            is_primary=True,
            is_active=True,
        )

        refresh = RefreshToken.for_user(self.identity)
        self.auth_headers = {
            "HTTP_AUTHORIZATION": f"Bearer {refresh.access_token}",
        }

    def test_default_workspace_is_primary(self):
        response = self.client.get(
            "/api/identity/workspace/",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["active_workspace"]["account_type"],
            "personal",
        )

    def test_header_selects_owned_active_workspace(self):
        response = self.client.get(
            "/api/identity/workspace/",
            HTTP_X_DEEPAFY_WORKSPACE="professional",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["active_workspace"]["account_type"],
            "professional",
        )

        self.personal.refresh_from_db()
        self.professional.refresh_from_db()

        self.assertTrue(self.personal.is_primary)
        self.assertFalse(self.professional.is_primary)

    def test_switch_validates_workspace_without_changing_primary(self):
        response = self.client.post(
            "/api/identity/workspace/switch/",
            data=json.dumps({"account_type": "professional"}),
            content_type="application/json",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["active_workspace"]["account_type"],
            "professional",
        )

        self.personal.refresh_from_db()
        self.professional.refresh_from_db()

        self.assertTrue(self.personal.is_primary)
        self.assertFalse(self.professional.is_primary)

    def test_inactive_workspace_is_rejected(self):
        response = self.client.get(
            "/api/identity/workspace/",
            HTTP_X_DEEPAFY_WORKSPACE="institution",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 403)

    def test_another_identity_workspace_is_rejected(self):
        response = self.client.get(
            "/api/identity/workspace/",
            HTTP_X_DEEPAFY_WORKSPACE="company",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 403)

    def test_workspace_context_requires_authentication(self):
        response = self.client.get("/api/identity/workspace/")
        self.assertEqual(response.status_code, 401)
