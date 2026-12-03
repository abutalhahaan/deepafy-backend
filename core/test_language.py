from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from identity.models import AccountType, UserIdentity
from core.models import UserLanguagePreference


class UserLanguagePreferenceAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = UserIdentity.objects.create(
            first_name="Language",
            last_name="User",
            username="language_user",
            email="language_user@example.com",
            is_active=True,
        )
        self.personal = AccountType.objects.create(
            identity=self.user,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )
        self.company = AccountType.objects.create(
            identity=self.user,
            account_type=AccountType.Type.COMPANY,
            is_primary=False,
            is_active=True,
        )
        refresh = RefreshToken.for_user(self.user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}"
        )
        self.url = "/api/core/language/preference/"

    def test_get_creates_english_default(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["language_code"], "en")
        self.assertTrue(
            UserLanguagePreference.objects.filter(
                identity=self.user,
                language_code="en",
            ).exists()
        )

    def test_patch_updates_to_bangla(self):
        response = self.client.patch(
            self.url,
            {"language_code": "bn"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["language_code"], "bn")
        self.assertEqual(response.data["language_name"], "Bangla")

    def test_patch_rejects_unsupported_language(self):
        response = self.client.patch(
            self.url,
            {"language_code": "ar"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_patch_rejects_non_string_language(self):
        response = self.client.patch(
            self.url,
            {"language_code": ["bn"]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_preference_is_shared_across_account_types(self):
        self.client.patch(
            self.url,
            {"language_code": "bn"},
            format="json",
        )

        self.personal.is_primary = False
        self.personal.save(update_fields=["is_primary"])
        self.company.is_primary = True
        self.company.save(update_fields=["is_primary"])

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["language_code"], "bn")
        self.assertEqual(
            UserLanguagePreference.objects.filter(identity=self.user).count(),
            1,
        )

    def test_requires_authentication(self):
        self.client.credentials()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)
