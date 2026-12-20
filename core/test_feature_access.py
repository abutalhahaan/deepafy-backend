from datetime import timedelta
from unittest.mock import patch

from django.http import JsonResponse
from django.test import TestCase, RequestFactory
from django.utils import timezone

from core.models import (
    FeatureAccessControl,
    UserFeatureTrial,
    UserPremiumSubscription,
    PremiumPackage,
)
from core.services.feature_access import (
    get_current_feature,
    get_feature_access,
)
from identity.models import UserIdentity, AccountType


class FeatureAccessWorkspaceTests(TestCase):

    def setUp(self):
        self.factory = RequestFactory()

        self.user = UserIdentity.objects.create(
            email="feature-test@example.com",
            username="feature_test",
        )

        self.personal = AccountType.objects.create(
            identity=self.user,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )

        self.professional = AccountType.objects.create(
            identity=self.user,
            account_type=AccountType.Type.PROFESSIONAL,
            is_active=True,
        )

        self.request = self.factory.get("/")
        self.request.user = self.user

        self.feature = FeatureAccessControl.objects.create(
            feature_key="test_feature",
            feature_name="Test Feature",
            account_type="personal",
            is_enabled=True,
            access_level="premium",
            trial_enabled=True,
            trial_days=7,
        )

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_unauthenticated_workspace_preserves_401(self, mock_workspace):
        error = JsonResponse(
            {"detail": "Authentication credentials were not provided."},
            status=401,
        )
        mock_workspace.return_value = (None, error)

        result = get_current_feature(self.request, "test_feature")

        self.assertEqual(result[3], 401)
        self.assertIsNone(result[0])

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_invalid_workspace_preserves_403(self, mock_workspace):
        error = JsonResponse(
            {"detail": "Selected workspace is not available."},
            status=403,
        )
        mock_workspace.return_value = (None, error)

        result = get_current_feature(self.request, "test_feature")

        self.assertEqual(result[3], 403)

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_missing_primary_workspace_preserves_404(self, mock_workspace):
        error = JsonResponse(
            {"detail": "No active primary workspace found."},
            status=404,
        )
        mock_workspace.return_value = (None, error)

        result = get_current_feature(self.request, "test_feature")

        self.assertEqual(result[3], 404)

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_account_type_mismatch_returns_403(self, mock_workspace):
        mock_workspace.return_value = (self.personal, None)

        result = get_current_feature(
            self.request,
            "test_feature",
            account_type="professional",
        )

        self.assertEqual(result[3], 403)
        self.assertIn("does not match", result[2])

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_unconfigured_feature_returns_404(self, mock_workspace):
        mock_workspace.return_value = (self.professional, None)

        result = get_current_feature(
            self.request,
            "test_feature",
        )

        self.assertEqual(result[3], 404)

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_free_feature_access(self, mock_workspace):
        mock_workspace.return_value = (self.personal, None)

        self.feature.access_level = "free"
        self.feature.save(update_fields=["access_level"])

        result = get_feature_access(
            self.request,
            "test_feature",
        )

        self.assertEqual(result["access"], "free")

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_premium_subscription_grants_access(self, mock_workspace):
        mock_workspace.return_value = (self.personal, None)

        package = PremiumPackage.objects.create(
            name="Test Premium",
            duration_days=30,
            price=100,
            is_active=True,
        )

        UserPremiumSubscription.objects.create(
            user=self.user,
            package=package,
            started_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
            is_active=True,
        )

        result = get_feature_access(
            self.request,
            "test_feature",
        )

        self.assertEqual(result["access"], "premium")
        self.assertTrue(result["premium_active"])

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_active_trial_grants_access(self, mock_workspace):
        mock_workspace.return_value = (self.personal, None)

        UserFeatureTrial.objects.create(
            user=self.user,
            feature=self.feature,
            started_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=7),
            is_active=True,
        )

        result = get_feature_access(
            self.request,
            "test_feature",
        )

        self.assertEqual(result["access"], "trial")
        self.assertTrue(result["trial_active"])

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_expired_trial_does_not_grant_access(self, mock_workspace):
        mock_workspace.return_value = (self.personal, None)

        UserFeatureTrial.objects.create(
            user=self.user,
            feature=self.feature,
            started_at=timezone.now() - timedelta(days=10),
            expires_at=timezone.now() - timedelta(days=3),
            is_active=True,
        )

        result = get_feature_access(
            self.request,
            "test_feature",
        )

        self.assertEqual(result["access"], "locked")
        self.assertFalse(result["trial_available"])


class FeatureAccessResolvedWorkspaceTests(TestCase):

    def setUp(self):
        self.user = UserIdentity.objects.create(
            email="workspace-feature@example.com",
            username="workspace_feature",
        )

        self.workspace = AccountType.objects.create(
            identity=self.user,
            account_type=AccountType.Type.INSTITUTION,
            is_primary=True,
            is_active=True,
        )

        self.request = RequestFactory().get("/")
        self.request.user = self.user

        self.feature = FeatureAccessControl.objects.create(
            feature_key="institution_test",
            feature_name="Institution Test",
            account_type="institution",
            is_enabled=True,
            access_level="free",
        )

    @patch("core.services.feature_access.resolve_active_workspace")
    def test_passed_workspace_skips_second_resolution(self, mock_workspace):
        from core.services.feature_access import get_feature_access

        result = get_feature_access(
            self.request,
            "institution_test",
            account_type="institution",
            workspace=self.workspace,
        )

        mock_workspace.assert_not_called()
        self.assertEqual(result["access"], "free")
