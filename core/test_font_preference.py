from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from identity.models import UserIdentity
from core.models import PersonalFontStyle, UserFontPreference


class UserFontPreferenceAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = UserIdentity.objects.create(
            first_name="Font",
            last_name="User",
            username="font_user",
            email="font_user@example.com",
            is_active=True,
        )
        self.english, _ = PersonalFontStyle.objects.get_or_create(
            font_key="lora",
            defaults={
                "font_name": "Lora",
                "font_family": "Lora",
                "language_support": "en",
                "is_enabled": True,
            },
        )
        self.bangla, _ = PersonalFontStyle.objects.get_or_create(
            font_key="noto_sans_bengali",
            defaults={
                "font_name": "Noto Sans Bengali",
                "font_family": "Noto Sans Bengali",
                "language_support": "bn",
                "is_enabled": True,
            },
        )
        self.english.is_enabled = True
        self.english.language_support = "en"
        self.english.save()
        self.bangla.is_enabled = True
        self.bangla.language_support = "bn"
        self.bangla.save()
        token = str(RefreshToken.for_user(self.user).access_token)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.url = "/api/core/font/preference/"

    def test_get_creates_default_preference(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["english_font"]["font_key"], "lora")
        self.assertEqual(response.data["bangla_font"]["font_key"], "noto_sans_bengali")
        self.assertTrue(UserFontPreference.objects.filter(identity=self.user).exists())

    def test_patch_updates_english_font(self):
        alternate, _ = PersonalFontStyle.objects.get_or_create(
            font_key="caveat",
            defaults={
                "font_name": "Caveat",
                "font_family": "Caveat",
                "language_support": "en",
                "is_enabled": True,
            },
        )
        alternate.is_enabled = True
        alternate.language_support = "en"
        alternate.save()
        response = self.client.patch(
            self.url, {"english_font": alternate.font_key}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["english_font"]["font_key"], "caveat")

    def test_patch_rejects_wrong_language_font(self):
        response = self.client.patch(
            self.url, {"english_font": self.bangla.font_key}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_patch_rejects_unknown_fields(self):
        response = self.client.patch(
            self.url, {"language_code": "bn"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_requires_authentication(self):
        self.client.credentials()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)
