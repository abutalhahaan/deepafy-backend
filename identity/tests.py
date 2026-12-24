import io
import json
from datetime import timedelta
from unittest.mock import patch

from django.core import mail

from PIL import Image

from rest_framework_simplejwt.tokens import RefreshToken

from django.core.files.uploadedfile import SimpleUploadedFile

from django.test import TestCase
from django.utils import timezone

from category_engine.models import Category

from companies.models import Country, Region

from .models import (
    AcademicBackground,
    AccountType,
    Follow,
    Hobby,
    JobExperience,
    Language,
    PersonalAccount,
    PersonalContact,
    PersonalHobby,
    PersonalInterestedCategory,
    PersonalLanguage,
    PasswordResetOTP,
    ProfessionalAccount,
    Skill,
    UserIdentity,
    SocialMediaPlatform,
    UserSocialMedia,
)


class UserIdentityTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="test@example.com",
            mobile_number="01700000000",
            status=UserIdentity.Status.ACTIVE,
        )

    def test_identity_creation(self):
        self.assertEqual(self.identity.email, "test@example.com")
        self.assertEqual(self.identity.mobile_number, "01700000000")
        self.assertEqual(self.identity.status, "active")

    def test_identity_uuid_created(self):
        self.assertIsNotNone(self.identity.user_id)

    def test_identity_string(self):
        self.assertEqual(
            str(self.identity),
            self.identity.email,
        )


class UserIdentityAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="api@example.com",
            mobile_number="01700000000",
            status=UserIdentity.Status.ACTIVE,
        )  

    def test_identity_update_api(self):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.patch(
            f"/api/identity/{self.identity.id}/update/",
            data={
                "mobile_number":
                    "01800000000",
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response.json()["mobile_number"],
            "01800000000",
        )              

    def test_identity_delete_api(self):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.delete(
            f"/api/identity/{self.identity.id}/delete/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertFalse(
            UserIdentity.objects.filter(
                id=self.identity.id
            ).exists()
        )


class AccountTypeTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="account@example.com",
        )

    def test_account_type_creation(self):
        account_type = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
        )

        self.assertEqual(account_type.identity, self.identity)
        self.assertEqual(account_type.account_type, "personal")
        self.assertTrue(account_type.is_primary)
        self.assertTrue(account_type.is_active)

    def test_account_type_string(self):
        account_type = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.PERSONAL,
        )

        self.assertIn("Personal Account", str(account_type))

class AccountTypeAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="account-api@example.com",
        )      

    def test_account_type_create_api(self):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.post(
            "/api/identity/account-types/create/",
            data={
                "identity_id": self.identity.id,
                "account_type":
                    AccountType.Type.PERSONAL,
                "is_primary": True,
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            201,
        )

        self.assertEqual(
            response.json()["account_type"],
            AccountType.Type.PERSONAL,
        )          


class AccountTypeSwitchAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="switch-owner@example.com",
            username="switch_owner",
        )
        self.other_identity = UserIdentity.objects.create(
            email="switch-other@example.com",
            username="switch_other",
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
        self.inactive_institution = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.INSTITUTION,
            is_primary=False,
            is_active=False,
        )

        refresh = RefreshToken.for_user(self.identity)
        self.auth_headers = {
            "HTTP_AUTHORIZATION": f"Bearer {refresh.access_token}",
        }

    def switch_account(self, identity_id, account_type):
        return self.client.post(
            "/api/identity/account-types/switch/",
            data={
                "identity_id": identity_id,
                "account_type": account_type,
            },
            content_type="application/json",
            **self.auth_headers,
        )

    def test_owner_can_switch_active_account_type(self):
        response = self.switch_account(
            self.identity.id,
            AccountType.Type.PROFESSIONAL,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["account_type"], "professional")
        self.assertTrue(response.json()["is_primary"])

        self.personal.refresh_from_db()
        self.professional.refresh_from_db()

        self.assertFalse(self.personal.is_primary)
        self.assertTrue(self.professional.is_primary)

    def test_owner_cannot_switch_to_inactive_account_type(self):
        response = self.switch_account(
            self.identity.id,
            AccountType.Type.INSTITUTION,
        )

        self.assertEqual(response.status_code, 404)

        self.personal.refresh_from_db()
        self.assertTrue(self.personal.is_primary)

    def test_owner_cannot_switch_another_identity_account_type(self):
        AccountType.objects.create(
            identity=self.other_identity,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )

        response = self.switch_account(
            self.other_identity.id,
            AccountType.Type.PERSONAL,
        )

        self.assertEqual(response.status_code, 403)


class PersonalAccountTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="personal@example.com",
        )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
        )

    def test_personal_account_creation(self):
        self.assertEqual(
            self.personal_account.identity,
            self.identity,
        )
        self.assertTrue(self.personal_account.is_active)

    def test_personal_account_bio(self):
        self.personal_account.bio = (
            "Professional sourcing and marketplace specialist."
        )
        self.personal_account.save()

        self.personal_account.refresh_from_db()

        self.assertEqual(
            self.personal_account.bio,
            "Professional sourcing and marketplace specialist.",
        )

    def test_personal_account_string(self):
        self.assertEqual(
            str(self.personal_account),
            f"Personal Account - {self.identity.user_id}",
        )


class PersonalAccountAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="personal-api@example.com",
        )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
        )

    def test_personal_account_update_api(self):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.patch(
            f"/api/identity/{self.identity.id}/personal-account/update/",
            data={
                "display_name": "Abu Talha",
                "bio": "Deepafy developer",
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response.json()["display_name"],
            "Abu Talha",
        )

        self.assertEqual(
            response.json()["bio"],
            "Deepafy developer",
        )

    def test_other_user_cannot_update_personal_account(self):
        other_identity = UserIdentity.objects.create(
            email="other-user@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.patch(
            f"/api/identity/{self.identity.id}/personal-account/update/",
            data={
                "display_name": "Unauthorized User",
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )   

    def test_unauthenticated_user_cannot_update_personal_account_photos(
        self,
    ):
        response = self.client.post(
            f"/api/identity/{self.identity.id}/personal-account/photos/",
        )

        self.assertEqual(
            response.status_code,
            401,
        )        

    def test_other_user_cannot_update_personal_account_photos(self):
        other_identity = UserIdentity.objects.create(
            email="other-photo-user@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.post(
            f"/api/identity/{self.identity.id}/personal-account/photos/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )    

    def test_owner_can_update_personal_account_photos(self):
        refresh = RefreshToken.for_user(
            self.identity
        )

        image_file = io.BytesIO()

        image = Image.new(
            "RGB",
            (100, 100),
            "white",
        )

        image.save(
            image_file,
            format="JPEG",
        )

        image_file.seek(0)

        uploaded_image = SimpleUploadedFile(
            "profile.jpg",
            image_file.getvalue(),
            content_type="image/jpeg",
        )   

        response = self.client.post(
            f"/api/identity/{self.identity.id}/personal-account/photos/",
            data={
                "profile_photo": uploaded_image,
            },
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )            

    def test_personal_account_create_api(self):
        new_identity = UserIdentity.objects.create(
            email="personal-create-api@example.com",
        )

        refresh = RefreshToken.for_user(
            new_identity
        )

        response = self.client.post(
            "/api/identity/personal-accounts/create/",
            data={
                "identity_id": new_identity.id,
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            201,
        )

        self.assertEqual(
            response.json()["identity_id"],
            new_identity.id,
        )

    def test_owner_can_update_personal_background_color(
        self,
    ):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.patch(
            f"/api/identity/"
            f"{self.identity.id}/"
            "personal-account/background-color/",
            data=json.dumps(
                {
                    "background_color": "#0A66C2",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response.json()["background_color"],
            "#0A66C2",
        )    

    def test_owner_can_update_personal_background_image(
        self,
    ):
        refresh = RefreshToken.for_user(
            self.identity
        )

        image_file = io.BytesIO()

        image = Image.new(
            "RGB",
            (1200, 400),
            "white",
        )

        image.save(
            image_file,
            format="JPEG",
        )

        image_file.seek(0)

        uploaded_image = SimpleUploadedFile(
            "background.jpg",
            image_file.getvalue(),
            content_type="image/jpeg",
        )

        response = self.client.post(
            f"/api/identity/"
            f"{self.identity.id}/"
            "personal-account/background-image/",
            data={
                "background_image": uploaded_image,
            },
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertIsNotNone(
            response.json()["background_image"]
        )            

class PersonalContactAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="contact-api@example.com",
            mobile_number="01711111111",
        )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
        )

        refresh = RefreshToken.for_user(
            self.identity
        )

        self.auth_headers = {
            "HTTP_AUTHORIZATION": (
                f"Bearer {refresh.access_token}"
            )
        }

    def test_personal_contact_model_creation(self):
        contact = PersonalContact.objects.create(
            personal_account=self.personal_account,
            contact_type=PersonalContact.ContactType.EMAIL,
            value="secondary@example.com",
            normalized_value="secondary@example.com",
        )

        self.assertEqual(
            contact.personal_account,
            self.personal_account,
        )

        self.assertEqual(
            contact.contact_type,
            PersonalContact.ContactType.EMAIL,
        )

    def test_personal_contact_list_api(self):
        PersonalContact.objects.create(
            personal_account=self.personal_account,
            contact_type=PersonalContact.ContactType.EMAIL,
            value="secondary@example.com",
            normalized_value="secondary@example.com",
        )

        response = self.client.get(
            f"/api/identity/personal-accounts/"
            f"{self.personal_account.id}/contacts/",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["results"]), 1)
        self.assertEqual(
            response.json()["results"][0]["value"],
            "secondary@example.com",
        )

    def test_personal_contact_create_primary_email_api(self):
        response = self.client.post(
            f"/api/identity/personal-accounts/"
            f"{self.personal_account.id}/contacts/",
            data=json.dumps({
                "contact_type": "email",
                "value": "primary@example.com",
                "is_primary": True,
            }),
            content_type="application/json",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.json()["value"],
            "primary@example.com",
        )
        self.assertTrue(response.json()["is_primary"])

        self.identity.refresh_from_db()

        self.assertEqual(
            self.identity.email,
            "primary@example.com",
        )

    def test_personal_contact_create_primary_phone_api(self):
        response = self.client.post(
            f"/api/identity/personal-accounts/"
            f"{self.personal_account.id}/contacts/",
            data=json.dumps({
                "contact_type": "phone",
                "value": "01812345678",
                "is_primary": True,
            }),
            content_type="application/json",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 201)

        self.identity.refresh_from_db()

        self.assertEqual(
            self.identity.mobile_number,
            "01812345678",
        )

    def test_duplicate_personal_contact_is_rejected(self):
        PersonalContact.objects.create(
            personal_account=self.personal_account,
            contact_type=PersonalContact.ContactType.EMAIL,
            value="duplicate@example.com",
            normalized_value="duplicate@example.com",
        )

        response = self.client.post(
            f"/api/identity/personal-accounts/"
            f"{self.personal_account.id}/contacts/",
            data=json.dumps({
                "contact_type": "email",
                "value": "DUPLICATE@example.com",
            }),
            content_type="application/json",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 400)

    def test_contact_matching_other_identity_email_is_rejected(self):
        response = self.client.post(
            f"/api/identity/personal-accounts/{self.personal_account.id}/contacts/",
            data=json.dumps({
                "contact_type": "email",
                "value": "contact-api@example.com",
            }),
            content_type="application/json",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 400)

    def test_contact_matching_other_identity_phone_is_rejected(self):
        response = self.client.post(
            f"/api/identity/personal-accounts/{self.personal_account.id}/contacts/",
            data=json.dumps({
                "contact_type": "phone",
                "value": "01711111111",
            }),
            content_type="application/json",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 400)

    def test_other_user_cannot_access_personal_contacts(self):
        other_identity = UserIdentity.objects.create(
            email="other-contact@example.com",
        )

        other_account = PersonalAccount.objects.create(
            identity=other_identity,
        )

        other_refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.get(
            f"/api/identity/personal-accounts/"
            f"{self.personal_account.id}/contacts/",
            HTTP_AUTHORIZATION=(
                f"Bearer {other_refresh.access_token}"
            ),
        )

        self.assertEqual(response.status_code, 403)

    def test_personal_contact_set_primary_api(self):
        first = PersonalContact.objects.create(
            personal_account=self.personal_account,
            contact_type=PersonalContact.ContactType.EMAIL,
            value="first@example.com",
            normalized_value="first@example.com",
            is_primary=True,
        )

        second = PersonalContact.objects.create(
            personal_account=self.personal_account,
            contact_type=PersonalContact.ContactType.EMAIL,
            value="second@example.com",
            normalized_value="second@example.com",
        )

        response = self.client.patch(
            f"/api/identity/personal-accounts/"
            f"{self.personal_account.id}/contacts/{second.id}/",
            data=json.dumps({
                "is_primary": True,
            }),
            content_type="application/json",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 200)

        first.refresh_from_db()
        second.refresh_from_db()
        self.identity.refresh_from_db()

        self.assertFalse(first.is_primary)
        self.assertTrue(second.is_primary)
        self.assertEqual(
            self.identity.email,
            "second@example.com",
        )

    def test_personal_contact_delete_primary_promotes_replacement(self):
        primary = PersonalContact.objects.create(
            personal_account=self.personal_account,
            contact_type=PersonalContact.ContactType.EMAIL,
            value="primary@example.com",
            normalized_value="primary@example.com",
            is_primary=True,
        )

        replacement = PersonalContact.objects.create(
            personal_account=self.personal_account,
            contact_type=PersonalContact.ContactType.EMAIL,
            value="replacement@example.com",
            normalized_value="replacement@example.com",
        )

        self.identity.email = "primary@example.com"
        self.identity.save(update_fields=["email"])

        response = self.client.delete(
            f"/api/identity/personal-accounts/"
            f"{self.personal_account.id}/contacts/{primary.id}/",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 200)

        replacement.refresh_from_db()
        self.identity.refresh_from_db()

        self.assertTrue(replacement.is_primary)
        self.assertEqual(
            self.identity.email,
            "replacement@example.com",
        )

    def test_personal_contact_delete_api(self):
        contact = PersonalContact.objects.create(
            personal_account=self.personal_account,
            contact_type=PersonalContact.ContactType.PHONE,
            value="01812345678",
            normalized_value="01812345678",
        )

        response = self.client.delete(
            f"/api/identity/personal-accounts/"
            f"{self.personal_account.id}/contacts/{contact.id}/",
            **self.auth_headers,
        )

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            PersonalContact.objects.filter(
                id=contact.id
            ).exists()
        )


class PersonalLanguageTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="language@example.com",
        )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
        )

        self.language = Language.objects.create(
            name="English",
            code="en",
        )

    def test_language_creation(self):
        self.assertEqual(self.language.name, "English")
        self.assertEqual(self.language.code, "en")
        self.assertTrue(self.language.is_active)

    def test_language_string(self):
        self.assertEqual(
            str(self.language),
            "English",
        )

    def test_personal_language_creation(self):
        personal_language = PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        self.assertEqual(
            personal_language.personal_account,
            self.personal_account,
        )

        self.assertEqual(
            personal_language.language,
            self.language,
        )

        self.assertEqual(
            personal_language.proficiency,
            "fluent",
        )

        self.assertTrue(personal_language.is_active)

    def test_personal_language_string(self):
        personal_language = PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        self.assertEqual(
            str(personal_language),
            (
                f"{self.identity.user_id} - "
                f"{self.language.name}"
            ),
        )

    def test_multiple_personal_languages_allowed(self):
        second_language = Language.objects.create(
            name="Bangla",
            code="bn",
        )

        PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=second_language,
            proficiency="native",
        )

        self.assertEqual(
            PersonalLanguage.objects.filter(
                personal_account=self.personal_account
            ).count(),
            2,
        )

    def test_duplicate_personal_language_not_allowed(self):
        PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        with self.assertRaises(Exception):
            PersonalLanguage.objects.create(
                personal_account=self.personal_account,
                language=self.language,
                proficiency="fluent",
            )

    def test_language_detail_patch_requires_authentication(self):
        personal_language = PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        response = self.client.patch(
            f"/api/identity/languages/{personal_language.id}/",
            data=json.dumps(
                {
                    "proficiency": "native",
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            401,
        )


    def test_language_detail_patch_other_user_forbidden(self):
        personal_language = PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        other_identity = UserIdentity.objects.create(
            email="other@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.patch(
            f"/api/identity/languages/{personal_language.id}/",
            data=json.dumps(
                {
                    "proficiency": "native",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )


    def test_language_detail_patch_owner_allowed(self):
        personal_language = PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.patch(
            f"/api/identity/languages/{personal_language.id}/",
            data=json.dumps(
                {
                    "proficiency": "native",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        personal_language.refresh_from_db()

        self.assertEqual(
            personal_language.proficiency,
            "native",
        )    

    def test_language_add_requires_authentication(self):
        response = self.client.post(
            f"/api/identity/{self.personal_account.id}/languages/",
            data=json.dumps(
                {
                    "language_id": self.language.id,
                    "proficiency": "fluent",
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            401,
        )

    def test_other_user_cannot_add_language(self):
        other_identity = UserIdentity.objects.create(
            email="other-language-add@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.post(
            f"/api/identity/{self.personal_account.id}/languages/",
            data=json.dumps(
                {
                    "language_id": self.language.id,
                    "proficiency": "fluent",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )

    def test_owner_can_add_language(self):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.post(
            f"/api/identity/{self.personal_account.id}/languages/",
            data=json.dumps(
                {
                    "language_id": self.language.id,
                    "proficiency": "fluent",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            201,
        )

    def test_language_delete_requires_authentication(self):
        personal_language = PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        response = self.client.delete(
            f"/api/identity/languages/{personal_language.id}/",
        )

        self.assertEqual(
            response.status_code,
            401,
        )

    def test_other_user_cannot_delete_language(self):
        personal_language = PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        other_identity = UserIdentity.objects.create(
            email="other-language-delete@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.delete(
            f"/api/identity/languages/{personal_language.id}/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )

    def test_owner_can_delete_language(self):
        personal_language = PersonalLanguage.objects.create(
            personal_account=self.personal_account,
            language=self.language,
            proficiency="fluent",
        )

        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.delete(
            f"/api/identity/languages/{personal_language.id}/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        personal_language.refresh_from_db()

        self.assertFalse(
            personal_language.is_active
        )            


class PersonalInterestedCategoryTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="interested@example.com",
        )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
        )

        self.category = Category.objects.create(
            name="T-Shirts",
            slug="t-shirts",
        )

    def test_interested_category_creation(self):
        interested_category = (
            PersonalInterestedCategory.objects.create(
                personal_account=self.personal_account,
                category=self.category,
            )
        )

        self.assertEqual(
            interested_category.personal_account,
            self.personal_account,
        )

        self.assertEqual(
            interested_category.category,
            self.category,
        )

        self.assertTrue(interested_category.is_active)

    def test_interested_category_string(self):
        interested_category = (
            PersonalInterestedCategory.objects.create(
                personal_account=self.personal_account,
                category=self.category,
            )
        )

        self.assertEqual(
            str(interested_category),
            (
                f"{self.identity.user_id} - "
                f"{self.category.name}"
            ),
        )

    def test_duplicate_interested_category_not_allowed(self):
        PersonalInterestedCategory.objects.create(
            personal_account=self.personal_account,
            category=self.category,
        )

        with self.assertRaises(Exception):
            PersonalInterestedCategory.objects.create(
                personal_account=self.personal_account,
                category=self.category,
            )

    def test_interested_category_list_api(self):
        PersonalInterestedCategory.objects.create(
            personal_account=self.personal_account,
            category=self.category,
        )

        response = self.client.get(
            f"/api/identity/{self.personal_account.id}/"
            "interested-categories/"
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        data = response.json()

        self.assertEqual(
            data["personal_account_id"],
            self.personal_account.id,
        )

        self.assertEqual(
            data["count"],
            1,
        )

        self.assertEqual(
            data["results"][0]["category"]["id"],
            self.category.id,
        )


    def test_interested_category_add_requires_authentication(
        self,
    ):
        response = self.client.post(
            f"/api/identity/{self.personal_account.id}/"
            "interested-categories/add/",
            data=json.dumps(
                {
                    "category_id": self.category.id,
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            401,
        )

    def test_other_user_cannot_add_interested_category(
        self,
    ):
        other_identity = UserIdentity.objects.create(
            email="other-interested-add@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.post(
            f"/api/identity/{self.personal_account.id}/"
            "interested-categories/add/",
            data=json.dumps(
                {
                    "category_id": self.category.id,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )

    def test_interested_category_remove_requires_authentication(
        self,
    ):
        PersonalInterestedCategory.objects.create(
            personal_account=self.personal_account,
            category=self.category,
        )

        response = self.client.delete(
            f"/api/identity/{self.personal_account.id}/"
            f"interested-categories/{self.category.id}/remove/",
        )

        self.assertEqual(
            response.status_code,
            401,
        )  

    def test_other_user_cannot_remove_interested_category(
        self,
    ):
        PersonalInterestedCategory.objects.create(
            personal_account=self.personal_account,
            category=self.category,
        )

        other_identity = UserIdentity.objects.create(
            email="other-interested-remove@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.delete(
            f"/api/identity/{self.personal_account.id}/"
            f"interested-categories/{self.category.id}/remove/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )              


    def test_interested_category_remove_api(self):
        PersonalInterestedCategory.objects.create(
            personal_account=self.personal_account,
            category=self.category,
        )

        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.delete(
            f"/api/identity/{self.personal_account.id}/"
            f"interested-categories/{self.category.id}/remove/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertFalse(
            PersonalInterestedCategory.objects.filter(
                personal_account=self.personal_account,
                category=self.category,
            ).exists()
        )

class PersonalHobbyTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="hobby@example.com",
        )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
        )

        self.hobby = Hobby.objects.create(
            name="Photography",
            slug="photography",
        )

    def test_hobby_creation(self):
        personal_hobby = PersonalHobby.objects.create(
            personal_account=self.personal_account,
            name=self.hobby.name
        )

        self.assertEqual(
            personal_hobby.personal_account,
            self.personal_account,
        )

        self.assertEqual(
            personal_hobby.name,
            self.hobby.name,
        )

        self.assertTrue(personal_hobby.is_active)

    def test_hobby_string(self):
        personal_hobby = PersonalHobby.objects.create(
            personal_account=self.personal_account,
            name=self.hobby.name
        )

        self.assertEqual(
            str(personal_hobby),
            f"{self.identity.user_id} - {self.hobby.name}",
        )

    def test_duplicate_hobby_not_allowed(self):
        PersonalHobby.objects.create(
            personal_account=self.personal_account,
            name=self.hobby.name,
        )

        with self.assertRaises(Exception):
            PersonalHobby.objects.create(
                personal_account=self.personal_account,
                name=self.hobby.name,
            )

    def test_hobby_add_requires_authentication(self):
        response = self.client.post(
            f"/api/identity/{self.personal_account.id}/"
            f"hobbies/add/",
            data=json.dumps(
                {
                    "hobby_id": self.hobby.id,
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            401,
        )

    def test_other_user_cannot_add_hobby(self):
        other_identity = UserIdentity.objects.create(
            email="other-hobby-add@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.post(
            f"/api/identity/{self.personal_account.id}/hobbies/add/",
            data=json.dumps(
                {
                    "name": self.hobby.name,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )

    def test_owner_can_add_hobby(self):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.post(
            f"/api/identity/{self.personal_account.id}/hobbies/add/",
            data=json.dumps(
                {
                    "name": self.hobby.name,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            201,
        )

    def test_hobby_remove_requires_authentication(self):
        PersonalHobby.objects.create(
            personal_account=self.personal_account,
            name=self.hobby.name,
        )

        response = self.client.delete(
            f"/api/identity/{self.personal_account.id}/"
            f"hobbies/{self.hobby.id}/remove/",
        )

        self.assertEqual(
            response.status_code,
            401,
        )

    def test_other_user_cannot_remove_hobby(self):
        PersonalHobby.objects.create(
            personal_account=self.personal_account,
            name=self.hobby.name,
        )

        other_identity = UserIdentity.objects.create(
            email="other-hobby-remove@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.delete(
            f"/api/identity/{self.personal_account.id}/"
            f"hobbies/{self.hobby.id}/remove/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )

    def test_owner_can_remove_hobby(self):
        PersonalHobby.objects.create(
            personal_account=self.personal_account,
            name=self.hobby.name,
        )

        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.delete(
            f"/api/identity/{self.personal_account.id}/"
            f"hobbies/{self.hobby.id}/remove/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertFalse(
            PersonalHobby.objects.filter(
                personal_account=self.personal_account,
                name=self.hobby.name,
            ).exists()
        )            


class AcademicBackgroundTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="academic@example.com",
        )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
        )

        self.region = Region.objects.create(
            name="Asia",
        )

        self.country = Country.objects.create(
            region=self.region,
            name="Bangladesh",
            code="BD",
            phone_code="+880",
        )

    def test_academic_background_creation(self):
        academic = AcademicBackground.objects.create(
            personal_account=self.personal_account,
            institution_name="University of Dhaka",
            institution_type="University",
            country=self.country,
            education_level="Undergraduate",
            degree_certificate="Bachelor of Science",
            field_of_study="Computer Science",
            specialization="Software Engineering",
            start_year=2018,
            end_year=2022,
            is_currently_studying=False,
            result_type="CGPA",
            result="3.75",
            description="Computer Science program.",
        )

        self.assertEqual(
            academic.institution_name,
            "University of Dhaka",
        )

        self.assertEqual(
            academic.degree_certificate,
            "Bachelor of Science",
        )

        self.assertEqual(
            academic.field_of_study,
            "Computer Science",
        )

        self.assertEqual(
            academic.country,
            self.country,
        )

    def test_multiple_academic_backgrounds_allowed(self):
        AcademicBackground.objects.create(
            personal_account=self.personal_account,
            institution_name="University of Dhaka",
            institution_type="University",
            country=self.country,
            education_level="Undergraduate",
            degree_certificate="Bachelor of Science",
            start_year=2018,
            end_year=2022,
        )

        AcademicBackground.objects.create(
            personal_account=self.personal_account,
            institution_name="BUET",
            institution_type="University",
            country=self.country,
            education_level="Postgraduate",
            degree_certificate="Master of Science",
            start_year=2023,
            end_year=2025,
        )

        self.assertEqual(
            AcademicBackground.objects.filter(
                personal_account=self.personal_account,
            ).count(),
            2,
        )

    def test_academic_background_string(self):
        academic = AcademicBackground.objects.create(
            personal_account=self.personal_account,
            institution_name="University of Dhaka",
            institution_type="University",
            country=self.country,
            education_level="Undergraduate",
            degree_certificate="Bachelor of Science",
            start_year=2018,
        )

        self.assertEqual(
            str(academic),
            "Bachelor of Science - University of Dhaka",
        )

    def test_academic_background_deleted_with_personal_account(self):
        AcademicBackground.objects.create(
            personal_account=self.personal_account,
            institution_name="University of Dhaka",
            institution_type="University",
            country=self.country,
            education_level="Undergraduate",
            degree_certificate="Bachelor of Science",
            start_year=2018,
        )

        self.personal_account.delete()

        self.assertEqual(
            AcademicBackground.objects.count(),
            0,
        )


class ProfessionalAccountAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="professional@example.com",
        )

        self.professional_account = (
            ProfessionalAccount.objects.create(
                identity=self.identity,
                professional_title="Software Engineer",
            )
        )

    def test_professional_account_update_requires_authentication(
        self,
    ):
        response = self.client.patch(
            f"/api/identity/{self.identity.id}/professional-account/update/",
            data=json.dumps(
                {
                    "professional_title":
                        "Senior Software Engineer",
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            401,
        )

    def test_professional_account_update_other_user_forbidden(
        self,
    ):
        other_identity = UserIdentity.objects.create(
            email="other-professional@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.patch(
            f"/api/identity/{self.identity.id}/professional-account/update/",
            data=json.dumps(
                {
                    "professional_title":
                        "Senior Software Engineer",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )

    def test_professional_account_update_owner_allowed(
        self,
    ):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.patch(
            f"/api/identity/{self.identity.id}/professional-account/update/",
            data=json.dumps(
                {
                    "professional_title":
                        "Senior Software Engineer",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.professional_account.refresh_from_db()

        self.assertEqual(
            self.professional_account.professional_title,
            "Senior Software Engineer",
        )

    def test_professional_account_create_owner_allowed(
        self,
    ):
        new_identity = UserIdentity.objects.create(
            email="professional-create@example.com",
        )

        refresh = RefreshToken.for_user(
            new_identity
        )

        response = self.client.post(
            "/api/identity/professional-accounts/create/",
            data={
                "identity_id": new_identity.id,
                "professional_title":
                    "Software Engineer",
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            201,
        )

        self.assertEqual(
            response.json()["identity_id"],
            new_identity.id,
        )


    def test_other_user_cannot_create_professional_account(
        self,
    ):
        target_identity = UserIdentity.objects.create(
            email="target-professional@example.com",
        )

        other_identity = UserIdentity.objects.create(
            email="other-professional-create@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.post(
            "/api/identity/professional-accounts/create/",
            data={
                "identity_id": target_identity.id,
                "professional_title":
                    "Unauthorized Professional",
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )        


    def test_owner_can_update_professional_background_image(
        self,
    ):
        refresh = RefreshToken.for_user(
            self.identity
        )

        image_file = io.BytesIO()

        image = Image.new(
            "RGB",
            (1200, 400),
            "white",
        )

        image.save(
            image_file,
            format="JPEG",
        )

        image_file.seek(0)

        uploaded_image = SimpleUploadedFile(
            "professional-background.jpg",
            image_file.getvalue(),
            content_type="image/jpeg",
        )

        response = self.client.post(
            f"/api/identity/"
            f"{self.identity.id}/"
            "professional-account/background-image/",
            data={
                "background_image": uploaded_image,
            },
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.professional_account.refresh_from_db()

        self.assertIsNotNone(
            self.professional_account.background_image
        )

        with self.professional_account.background_image.open(
            "rb"
        ) as saved_image:
            processed_image = Image.open(
                saved_image
            )

            self.assertEqual(
                processed_image.size,
                (1920, 1080),
            )


class JobExperienceTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="job@example.com",
        )

        self.professional_account = ProfessionalAccount.objects.create(
            identity=self.identity,
            professional_title="Software Engineer",
        )

    def test_job_experience_creation(self):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
            employment_type="Full-time",
            location="Dhaka",
            start_date="2022-01-01",
            end_date="2024-12-31",
            is_current=False,
            description="Backend and API development.",
        )

        self.assertEqual(
            experience.professional_account,
            self.professional_account,
        )

        self.assertEqual(
            experience.company,
            "ABC Technologies",
        )

        self.assertEqual(
            experience.job_title,
            "Software Engineer",
        )

        self.assertEqual(
            experience.employment_type,
            "Full-time",
        )

        self.assertEqual(
            experience.location,
            "Dhaka",
        )

    def test_multiple_job_experiences_allowed(self):
        JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        JobExperience.objects.create(
            professional_account=self.professional_account,
            company="XYZ Solutions",
            job_title="Senior Software Engineer",
        )

        self.assertEqual(
            JobExperience.objects.filter(
                professional_account=self.professional_account
            ).count(),
            2,
        )

    def test_current_job_experience(self):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="Current Company",
            job_title="Senior Engineer",
            is_current=True,
        )

        self.assertTrue(experience.is_current)
        self.assertIsNone(experience.end_date)

    def test_job_experience_string(self):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        self.assertEqual(
            str(experience),
            "Software Engineer - ABC Technologies",
        )

    def test_job_experience_deleted_with_professional_account(self):
        JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        self.professional_account.delete()

        self.assertEqual(
            JobExperience.objects.count(),
            0,
        )


class JobExperienceAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="api-job@example.com",
        )

        self.professional_account = ProfessionalAccount.objects.create(
            identity=self.identity,
            professional_title="Software Engineer",
        )

    def test_job_experience_create_requires_authentication(
        self,
    ):
        response = self.client.post(
            "/api/identity/job-experiences/create/",
            data=json.dumps(
                {
                    "professional_account_id":
                        self.professional_account.id,
                    "company": "ABC Technologies",
                    "job_title": "Software Engineer",
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            401,
        )

    def test_other_user_cannot_create_job_experience(
        self,
    ):
        other_identity = UserIdentity.objects.create(
            email="other-job-create@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.post(
            "/api/identity/job-experiences/create/",
            data=json.dumps(
                {
                    "professional_account_id":
                        self.professional_account.id,
                    "company": "Unauthorized Company",
                    "job_title": "Unauthorized Job",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )        

    def test_job_experience_create_api(self):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.post(
            "/api/identity/job-experiences/create/",
            data=json.dumps(
                {
                    "professional_account_id":
                        self.professional_account.id,
                    "company": "ABC Technologies",
                    "job_title": "Software Engineer",
                    "employment_type": "Full-time",
                    "location": "Dhaka",
                    "start_date": "2022-01-01",
                    "is_current": True,
                    "description": "Backend development.",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(response.status_code, 201)

        self.assertEqual(
            response.json()["company"],
            "ABC Technologies",
        )

        self.assertTrue(
            JobExperience.objects.filter(
                professional_account=self.professional_account,
                company="ABC Technologies",
            ).exists()
        )

    def test_job_experience_list_api(self):
        JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        response = self.client.get(
            f"/api/identity/{self.identity.id}/job-experiences/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)

    def test_job_experience_detail_api(self):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        response = self.client.get(
            f"/api/identity/job-experiences/{experience.id}/"
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json()["job_title"],
            "Software Engineer",
        )

    def test_job_experience_update_requires_authentication(
        self,
    ):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        response = self.client.patch(
            f"/api/identity/job-experiences/"
            f"{experience.id}/update/",
            data=json.dumps(
                {
                    "job_title": "Unauthorized Update",
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            401,
        )        

    def test_other_user_cannot_update_job_experience(
        self,
    ):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        other_identity = UserIdentity.objects.create(
            email="other-job-update@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.patch(
            f"/api/identity/job-experiences/{experience.id}/update/",
            data=json.dumps(
                {
                    "job_title":
                        "Unauthorized Update",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )        

    def test_job_experience_update_api(self):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.patch(
            f"/api/identity/job-experiences/{experience.id}/update/",
            data=json.dumps(
                {
                    "job_title":
                        "Senior Software Engineer",
                    "company":
                        "XYZ Solutions",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        experience.refresh_from_db()

        self.assertEqual(
            experience.job_title,
            "Senior Software Engineer",
        )

        self.assertEqual(
            experience.company,
            "XYZ Solutions",
        )    

    def test_job_experience_delete_requires_authentication(
        self,
    ):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        response = self.client.delete(
            f"/api/identity/job-experiences/"
            f"{experience.id}/delete/",
        )

        self.assertEqual(
            response.status_code,
            401,
        )        

    def test_other_user_cannot_delete_job_experience(
        self,
    ):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        other_identity = UserIdentity.objects.create(
            email="other-job-delete@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.delete(
            f"/api/identity/job-experiences/{experience.id}/delete/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )        

    def test_job_experience_delete_api(self):
        experience = JobExperience.objects.create(
            professional_account=self.professional_account,
            company="ABC Technologies",
            job_title="Software Engineer",
        )

        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.delete(
            f"/api/identity/job-experiences/{experience.id}/delete/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertFalse(
            JobExperience.objects.filter(
                id=experience.id
            ).exists()
        )


class SkillTests(TestCase):
    def setUp(self):
        self.skill = Skill.objects.create(
            name="Python",
            slug="python",
        )

    def test_skill_creation(self):
        self.assertEqual(self.skill.name, "Python")
        self.assertEqual(self.skill.slug, "python")
        self.assertTrue(self.skill.is_active)

    def test_skill_string(self):
        self.assertEqual(
            str(self.skill),
            "Python",
        )

    def test_multiple_skills_allowed(self):
        Skill.objects.create(
            name="Django",
            slug="django",
        )

        self.assertEqual(
            Skill.objects.count(),
            2,
        )

    def test_skill_deleted(self):
        skill_id = self.skill.id

        self.skill.delete()

        self.assertFalse(
            Skill.objects.filter(
                id=skill_id
            ).exists()
        )


class SkillAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="api-skill@example.com",
        )

        self.professional_account = ProfessionalAccount.objects.create(
            identity=self.identity,
            professional_title="Software Engineer",
        )

        self.skill = Skill.objects.create(
            name="Python",
            slug="python",
        )

    def test_skill_create_api(self):
        response = self.client.post(
            "/api/identity/skills/create/",
            data={
                "name": "Django",
                "slug": "django",
            },
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            410,
        )

        self.assertFalse(
            Skill.objects.filter(
                name="Django"
            ).exists()
        )

    def test_skill_list_api(self):
        response = self.client.get(
            "/api/identity/skills/"
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response.json()["count"],
            1,
        )


class AcademicBackgroundAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="api-academic@example.com",
        )

        self.personal_account = (
            PersonalAccount.objects.create(
                identity=self.identity,
            )
        )

        self.region = Region.objects.create(
            name="Asia",
        )

        self.country = Country.objects.create(
            region=self.region,
            name="Bangladesh",
            code="BD",
        )

    def test_academic_background_create_requires_authentication(
        self,
    ):
        response = self.client.post(
            "/api/identity/academic-backgrounds/create/",
            data=json.dumps(
                {
                    "personal_account_id":
                        self.personal_account.id,
                    "institution_name":
                        "Dhaka University",
                    "institution_type":
                        "University",
                    "country_id":
                        self.country.id,
                    "education_level":
                        "Bachelor",
                    "degree_certificate":
                        "BSc",
                    "start_year":
                        2020,
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(
            response.status_code,
            401,
        )

    def test_other_user_cannot_create_academic_background(
        self,
    ):
        other_identity = UserIdentity.objects.create(
            email="other-academic-create@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.post(
            "/api/identity/academic-backgrounds/create/",
            data=json.dumps(
                {
                    "personal_account_id":
                        self.personal_account.id,
                    "institution_name":
                        "Dhaka University",
                    "institution_type":
                        "University",
                    "country_id":
                        self.country.id,
                    "education_level":
                        "Bachelor",
                    "degree_certificate":
                        "BSc",
                    "start_year":
                        2020,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )

    def test_owner_can_create_academic_background(
        self,
    ):
        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.post(
            "/api/identity/academic-backgrounds/create/",
            data=json.dumps(
                {
                    "personal_account_id":
                        self.personal_account.id,
                    "institution_name":
                        "Dhaka University",
                    "institution_type":
                        "University",
                    "country_id":
                        self.country.id,
                    "education_level":
                        "Bachelor",
                    "degree_certificate":
                        "BSc",
                    "start_year":
                        2020,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            201,
        )

    def test_other_user_cannot_update_academic_background(
        self,
    ):
        academic = AcademicBackground.objects.create(
            personal_account=self.personal_account,
            institution_name="Dhaka University",
            institution_type="University",
            country=self.country,
            education_level="Bachelor",
            degree_certificate="BSc",
            start_year=2020,
        )

        other_identity = UserIdentity.objects.create(
            email="other-academic-update@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.patch(
            f"/api/identity/academic-backgrounds/"
            f"{academic.id}/update/",
            data=json.dumps(
                {
                    "result": "3.80",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )

    def test_owner_can_update_academic_background(
        self,
    ):
        academic = AcademicBackground.objects.create(
            personal_account=self.personal_account,
            institution_name="Dhaka University",
            institution_type="University",
            country=self.country,
            education_level="Bachelor",
            degree_certificate="BSc",
            start_year=2020,
        )

        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.patch(
            f"/api/identity/academic-backgrounds/"
            f"{academic.id}/update/",
            data=json.dumps(
                {
                    "result": "3.80",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_other_user_cannot_delete_academic_background(
        self,
    ):
        academic = AcademicBackground.objects.create(
            personal_account=self.personal_account,
            institution_name="Dhaka University",
            institution_type="University",
            country=self.country,
            education_level="Bachelor",
            degree_certificate="BSc",
            start_year=2020,
        )

        other_identity = UserIdentity.objects.create(
            email="other-academic-delete@example.com",
        )

        refresh = RefreshToken.for_user(
            other_identity
        )

        response = self.client.delete(
            f"/api/identity/academic-backgrounds/"
            f"{academic.id}/delete/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
        )

    def test_owner_can_delete_academic_background(
        self,
    ):
        academic = AcademicBackground.objects.create(
            personal_account=self.personal_account,
            institution_name="Dhaka University",
            institution_type="University",
            country=self.country,
            education_level="Bachelor",
            degree_certificate="BSc",
            start_year=2020,
        )

        refresh = RefreshToken.for_user(
            self.identity
        )

        response = self.client.delete(
            f"/api/identity/academic-backgrounds/"
            f"{academic.id}/delete/",
            HTTP_AUTHORIZATION=(
                f"Bearer {refresh.access_token}"
            ),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertFalse(
            AcademicBackground.objects.filter(
                id=academic.id
            ).exists()
        )        

class SignupSerializerTests(TestCase):
    def test_signup_creates_primary_email_and_phone_contacts(self):
        from .serializers import SignupSerializer

        serializer = SignupSerializer(data={
            "first_name": "Test",
            "last_name": "User",
            "username": "testsignup",
            "email": "testsignup@example.com",
            "mobile_number": "01812345678",
            "password": "TestPassword123",
        })

        self.assertTrue(serializer.is_valid(), serializer.errors)

        identity = serializer.save()
        personal_account = PersonalAccount.objects.get(
            identity=identity
        )

        email_contact = PersonalContact.objects.get(
            personal_account=personal_account,
            contact_type=PersonalContact.ContactType.EMAIL,
        )

        phone_contact = PersonalContact.objects.get(
            personal_account=personal_account,
            contact_type=PersonalContact.ContactType.PHONE,
        )

        self.assertEqual(
            email_contact.value,
            "testsignup@example.com",
        )
        self.assertEqual(
            email_contact.normalized_value,
            "testsignup@example.com",
        )
        self.assertTrue(email_contact.is_primary)

        self.assertEqual(
            phone_contact.value,
            "01812345678",
        )
        self.assertEqual(
            phone_contact.normalized_value,
            "01812345678",
        )
        self.assertTrue(phone_contact.is_primary)


class UserSocialMediaTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="social@example.com",
            mobile_number="01711111111",
            status=UserIdentity.Status.ACTIVE,
        )
        self.platform = SocialMediaPlatform.objects.create(
            name="LinkedIn",
            slug="linkedin",
            url_template="https://www.linkedin.com/in/{username}/",
            is_active=True,
            display_order=1,
        )

    def test_social_media_url_generated(self):
        social_media = UserSocialMedia.objects.create(
            identity=self.identity,
            platform=self.platform,
            username="testuser123",
        )

        self.assertEqual(
            social_media.url,
            "https://www.linkedin.com/in/testuser123/",
        )

    def test_one_platform_per_identity(self):
        UserSocialMedia.objects.create(
            identity=self.identity,
            platform=self.platform,
            username="testuser123",
        )

        with self.assertRaises(Exception):
            UserSocialMedia.objects.create(
                identity=self.identity,
                platform=self.platform,
                username="anotheruser",
            )


class UserSocialMediaAPITests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="socialapi@example.com",
            mobile_number="01722222222",
            status=UserIdentity.Status.ACTIVE,
        )
        self.platform = SocialMediaPlatform.objects.create(
            name="LinkedIn",
            slug="linkedin-api",
            url_template="https://www.linkedin.com/in/{username}/",
            is_active=True,
            display_order=1,
        )
        refresh = RefreshToken.for_user(self.identity)
        self.auth_header = f"Bearer {refresh.access_token}"

    def test_platform_list_api(self):
        response = self.client.get(
            "/api/identity/social-media/platforms/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(
            response.json()["results"][0]["slug"],
            "linkedin-api",
        )

    def test_social_media_create_api(self):
        response = self.client.post(
            "/api/identity/social-media/create/",
            data=json.dumps({
                "platform_id": self.platform.id,
                "username": "apiuser123",
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=self.auth_header,
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.json()["url"],
            "https://www.linkedin.com/in/apiuser123/",
        )

    def test_social_media_update_api(self):
        social_media = UserSocialMedia.objects.create(
            identity=self.identity,
            platform=self.platform,
            username="oldusername",
        )
        response = self.client.patch(
            f"/api/identity/social-media/{social_media.id}/",
            data=json.dumps({"username": "newusername"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=self.auth_header,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["url"],
            "https://www.linkedin.com/in/newusername/",
        )

    def test_social_media_delete_api(self):
        social_media = UserSocialMedia.objects.create(
            identity=self.identity,
            platform=self.platform,
            username="deleteuser",
        )
        response = self.client.delete(
            f"/api/identity/social-media/{social_media.id}/",
            HTTP_AUTHORIZATION=self.auth_header,
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            UserSocialMedia.objects.filter(
                id=social_media.id
            ).exists()
        )

class FollowTests(TestCase):
    def setUp(self):
        self.follower = UserIdentity.objects.create(
            email="follower@example.com",
        )

        self.following = UserIdentity.objects.create(
            email="following@example.com",
        )

    def test_follow_creation(self):
        follow = Follow.objects.create(
            follower=self.follower,
            following=self.following,
        )

        self.assertEqual(follow.follower, self.follower)
        self.assertEqual(follow.following, self.following)
        self.assertIsNotNone(follow.created_at)

    def test_duplicate_follow_is_blocked(self):
        Follow.objects.create(
            follower=self.follower,
            following=self.following,
        )

        with self.assertRaises(Exception):
            Follow.objects.create(
                follower=self.follower,
                following=self.following,
            )

    def test_self_follow_is_blocked(self):
        with self.assertRaises(Exception):
            Follow.objects.create(
                follower=self.follower,
                following=self.follower,
            )

    def test_follow_reverse_relations(self):
        Follow.objects.create(
            follower=self.follower,
            following=self.following,
        )

        self.assertEqual(
            self.follower.following.count(),
            1,
        )

        self.assertEqual(
            self.following.followers.count(),
            1,
        )

        self.assertEqual(
            self.follower.following.first().following,
            self.following,
        )

        self.assertEqual(
            self.following.followers.first().follower,
            self.follower,
        )

class FollowAPITests(TestCase):
    def setUp(self):
        self.follower = UserIdentity.objects.create(
            email="api-follower@example.com",
        )

        self.following = UserIdentity.objects.create(
            email="api-following@example.com",
        )

        self.follower_account = PersonalAccount.objects.create(
            identity=self.follower,
            display_name="API Follower",
            username="api-follower",
        )

        self.following_account = PersonalAccount.objects.create(
            identity=self.following,
            display_name="API Following",
            username="api-following",
        )

        refresh = RefreshToken.for_user(self.follower)
        self.access_token = str(refresh.access_token)

    def auth_headers(self):
        return {
            "HTTP_AUTHORIZATION": f"Bearer {self.access_token}",
        }

    def create_follow(self, follower, following):
        from django.contrib.contenttypes.models import ContentType

        follower_account = PersonalAccount.objects.get(identity=follower)
        following_account = PersonalAccount.objects.get(identity=following)

        content_type = ContentType.objects.get_for_model(
            PersonalAccount,
            for_concrete_model=False,
        )

        return Follow.objects.create(
            follower=follower,
            following=following,
            follower_account_content_type=content_type,
            follower_account_object_id=str(follower_account.pk),
            following_account_content_type=content_type,
            following_account_object_id=str(following_account.pk),
        )

    def test_follow_create_api(self):
        response = self.client.post(
            f"/api/identity/follows/{self.following.id}/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "following")

        self.assertTrue(
            Follow.objects.filter(
                follower=self.follower,
                following=self.following,
            ).exists()
        )

    def test_follow_duplicate_api(self):
        self.create_follow(self.follower, self.following)

        response = self.client.post(
            f"/api/identity/follows/{self.following.id}/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["created"])

        self.assertEqual(
            Follow.objects.filter(
                follower=self.follower,
                following=self.following,
            ).count(),
            1,
        )

    def test_follow_self_api(self):
        response = self.client.post(
            f"/api/identity/follows/{self.follower.id}/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "You cannot follow yourself.",
        )

    def test_follow_unknown_user_api(self):
        response = self.client.post(
            "/api/identity/follows/999999/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 404)

    def test_unfollow_api(self):
        self.create_follow(self.follower, self.following)

        response = self.client.delete(
            f"/api/identity/follows/{self.following.id}/remove/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "not_following")

        self.assertFalse(
            Follow.objects.filter(
                follower=self.follower,
                following=self.following,
            ).exists()
        )

    def test_follow_status_api(self):
        response = self.client.get(
            f"/api/identity/follows/{self.following.id}/status/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        self.assertEqual(response.json()["status"], "not_following")
        self.assertFalse(response.json()["is_following"])
        self.assertEqual(response.json()["followers_count"], 0)
        self.assertEqual(response.json()["following_count"], 0)

        self.create_follow(self.follower, self.following)

        response = self.client.get(
            f"/api/identity/follows/{self.following.id}/status/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "following")
        self.assertTrue(response.json()["is_following"])
        self.assertEqual(response.json()["followers_count"], 1)

    def test_follow_status_self_api(self):
        response = self.client.get(
            f"/api/identity/follows/{self.follower.id}/status/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "self")
        self.assertFalse(response.json()["is_following"])

    def test_follow_status_unknown_user_api(self):
        response = self.client.get(
            "/api/identity/follows/999999/status/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "User not found.")

    def test_followers_list_api(self):
        self.create_follow(self.follower, self.following)

        response = self.client.get(
            f"/api/identity/follows/{self.following.id}/followers/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        self.assertEqual(response.json()["count"], 1)

        followers = response.json()["followers"]
        self.assertEqual(len(followers), 1)
        self.assertEqual(followers[0]["id"], self.follower.id)
        self.assertEqual(
            followers[0]["username"],
            self.follower.username,
        )

    def test_following_list_api(self):
        self.create_follow(self.follower, self.following)

        response = self.client.get(
            f"/api/identity/follows/{self.follower.id}/following/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        self.assertEqual(response.json()["count"], 1)

        following = response.json()["following"]
        self.assertEqual(len(following), 1)
        self.assertEqual(following[0]["id"], self.following.id)
        self.assertEqual(
            following[0]["username"],
            self.following.username,
        )

    def test_followers_list_multiple_api(self):
        self.create_follow(self.follower, self.following)
        self.create_follow(self.following, self.follower)

        response = self.client.get(
            f"/api/identity/follows/{self.following.id}/followers/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)

        response = self.client.get(
            f"/api/identity/follows/{self.follower.id}/followers/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)

    def test_followers_list_unknown_user_api(self):
        response = self.client.get(
            "/api/identity/follows/999999/followers/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "User not found.")

    def test_following_list_unknown_user_api(self):
        response = self.client.get(
            "/api/identity/follows/999999/following/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "User not found.")

    def test_followers_list_requires_authentication(self):
        self.client.logout()

        response = self.client.get(
            f"/api/identity/follows/{self.following.id}/followers/",
        )

        self.assertEqual(response.status_code, 401)

    def test_following_list_requires_authentication(self):
        self.client.logout()

        response = self.client.get(
            f"/api/identity/follows/{self.follower.id}/following/",
        )

        self.assertEqual(response.status_code, 401)

    def test_follow_status_requires_authentication(self):
        self.client.logout()

        response = self.client.get(
            f"/api/identity/follows/{self.following.id}/status/"
        )

        self.assertEqual(response.status_code, 401)

    def test_follow_status_following_count(self):
        self.create_follow(self.follower, self.following)

        response = self.client.get(
            f"/api/identity/follows/{self.follower.id}/status/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["following_count"], 1)
        self.assertEqual(response.json()["followers_count"], 0)

    def test_unfollow_when_not_following_api(self):
        response = self.client.delete(
            f"/api/identity/follows/{self.following.id}/remove/",
            **self.auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["already_removed"])


class TrustedLocationLoginTests(TestCase):
    def setUp(self):
        from security.models import SecurityPreference, TrustedLocation
        from security.trusted_location_verification import (
            issue_trusted_location_verification,
        )

        self.identity = UserIdentity.objects.create(
            email="trusted-login@example.com",
            username="trusted-login",
            mobile_number="01900000000",
            status=UserIdentity.Status.ACTIVE,
            is_active=True,
        )
        self.identity.set_password("SecureTestPass123!")
        self.identity.save(update_fields=["password"])

        self.preference = SecurityPreference.objects.get(
            profile__identity=self.identity,
        )
        self.location = TrustedLocation.objects.create(
            profile=self.preference.profile,
            name="Home",
            latitude="23.810300",
            longitude="90.412500",
            radius_meters=10000,
            is_active=True,
        )
        self.issue_token = issue_trusted_location_verification

    def login(self, token=None):
        payload = {
            "identifier": self.identity.username,
            "password": "SecureTestPass123!",
        }
        if token is not None:
            payload["location_verification_token"] = token

        return self.client.post(
            "/api/identity/login/",
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_restriction_on_valid_token_allows_login(self):
        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        token = self.issue_token(self.identity)
        response = self.login(token)

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())

    def test_restriction_on_missing_token_blocks_login(self):
        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        response = self.login()

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"],
            "trusted_location_verification_required",
        )

    def test_restriction_on_invalid_token_blocks_login(self):
        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        response = self.login("invalid-token")

        self.assertEqual(response.status_code, 403)


    def test_restriction_on_without_active_location_allows_login(self):
        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])
        self.location.is_active = False
        self.location.save(update_fields=["is_active"])

        response = self.login()

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())

    def test_restriction_off_allows_login_without_token(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        response = self.login()

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())



class TwoFactorLoginTests(TestCase):
    def setUp(self):
        import pyotp
        from security.models import SecurityProfile, SecurityMethod
        from security.two_factor import (
            generate_totp_secret,
            encrypt_totp_secret,
        )

        self.identity = UserIdentity.objects.create(
            email="twofactor-login@example.com",
            username="twofactor-login",
            mobile_number="01800000002",
            status=UserIdentity.Status.ACTIVE,
            is_active=True,
        )
        self.identity.set_password("SecureTestPass123!")
        self.identity.save(update_fields=["password"])

        self.profile = SecurityProfile.objects.get(
            identity=self.identity,
        )
        self.secret = generate_totp_secret()

        self.method = SecurityMethod.objects.create(
            profile=self.profile,
            method=SecurityMethod.Method.TOTP,
            status=SecurityMethod.Status.ACTIVE,
            is_primary=True,
            encrypted_secret=encrypt_totp_secret(self.secret),
        )

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

    def login(self):
        return self.client.post(
            "/api/identity/login/",
            data=json.dumps({
                "identifier": self.identity.username,
                "password": "SecureTestPass123!",
            }),
            content_type="application/json",
        )

    def verify_challenge(self, challenge_token, code=None, recovery_code=None):
        payload = {"challenge_token": challenge_token}
        if code is not None:
            payload["code"] = code
        if recovery_code is not None:
            payload["recovery_code"] = recovery_code

        return self.client.post(
            "/api/security/verify-two-factor-login/",
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_login_with_2fa_returns_challenge_without_jwt(self):
        response = self.login()
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(data["two_factor_required"])
        self.assertIn("challenge_token", data)
        self.assertNotIn("access", data)
        self.assertNotIn("refresh", data)
        self.assertEqual(data["expires_in"], 300)

    def test_valid_totp_challenge_returns_jwt(self):
        import pyotp

        login_response = self.login()
        challenge_token = login_response.json()["challenge_token"]
        code = pyotp.TOTP(self.secret).now()

        response = self.verify_challenge(challenge_token, code)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", data)
        self.assertIn("refresh", data)
        self.assertFalse(data["recovery_code_used"])

    def test_three_invalid_totp_attempts_lock_login_for_two_minutes(self):
        login_response = self.login()
        challenge_token = login_response.json()["challenge_token"]

        for _ in range(3):
            response = self.verify_challenge(challenge_token, "000000")

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 429)
        self.assertEqual(
            self.profile.two_factor_verification_attempts,
            3,
        )
        self.assertIsNotNone(self.profile.two_factor_locked_until)

        blocked_response = self.verify_challenge(
            challenge_token,
            "000000",
        )
        self.assertEqual(blocked_response.status_code, 429)



    def test_valid_recovery_code_returns_jwt_and_is_one_time(self):
        from security.two_factor import replace_recovery_codes, consume_recovery_code

        recovery_codes = replace_recovery_codes(self.profile)
        recovery_code = recovery_codes[0]

        login_response = self.login()
        challenge_token = login_response.json()["challenge_token"]

        response = self.verify_challenge(
            challenge_token,
            recovery_code=recovery_code,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())
        self.assertIn("refresh", response.json())
        self.assertTrue(response.json()["recovery_code_used"])
        self.assertFalse(consume_recovery_code(self.profile, recovery_code))


    def test_expired_challenge_is_rejected(self):
        import hashlib
        from datetime import timedelta
        from django.utils import timezone
        from security.models import TwoFactorLoginChallenge

        login_response = self.login()
        challenge_token = login_response.json()["challenge_token"]
        token_hash = hashlib.sha256(challenge_token.encode()).hexdigest()

        TwoFactorLoginChallenge.objects.filter(
            token_hash=token_hash,
        ).update(expires_at=timezone.now() - timedelta(seconds=1))

        response = self.verify_challenge(
            challenge_token,
            code="000000",
        )

        self.assertEqual(response.status_code, 401)
        self.assertIn("expired", response.json()["detail"].lower())

    def test_consumed_challenge_cannot_be_reused(self):
        import pyotp

        login_response = self.login()
        challenge_token = login_response.json()["challenge_token"]
        code = pyotp.TOTP(self.secret).now()

        first_response = self.verify_challenge(challenge_token, code)
        self.assertEqual(first_response.status_code, 200)

        second_response = self.verify_challenge(
            challenge_token,
            code,
        )
        self.assertEqual(second_response.status_code, 401)


class PasswordLoginProtectionTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="password-login@example.com",
            username="password-login",
            mobile_number="01700000004",
            status=UserIdentity.Status.ACTIVE,
            is_active=True,
        )
        self.identity.set_password("SecureTestPass123!")
        self.identity.save(update_fields=["password"])

        from security.models import SecurityProfile
        self.profile = SecurityProfile.objects.get(
            identity=self.identity,
        )

    def login(self, password):
        return self.client.post(
            "/api/identity/login/",
            data=json.dumps({
                "identifier": self.identity.username,
                "password": password,
            }),
            content_type="application/json",
        )

    def test_wrong_password_increments_counter(self):
        response = self.login("WrongPassword123!")

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.profile.failed_password_attempts, 1)

    def test_third_wrong_password_locks_login(self):
        self.login("WrongPassword123!")
        self.login("WrongPassword123!")
        response = self.login("WrongPassword123!")

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["code"], "password_login_locked")
        self.assertEqual(self.profile.failed_password_attempts, 3)
        self.assertIsNotNone(self.profile.password_login_locked_until)

    def test_correct_password_is_rejected_during_lockout(self):
        for _ in range(3):
            self.login("WrongPassword123!")

        response = self.login("SecureTestPass123!")

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["code"], "password_login_locked")

    def test_successful_login_resets_failed_attempts(self):
        self.login("WrongPassword123!")
        self.login("WrongPassword123!")

        response = self.login("SecureTestPass123!")

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())
        self.assertEqual(self.profile.failed_password_attempts, 0)
        self.assertIsNone(self.profile.password_login_locked_until)

    def test_sixth_failed_attempt_disables_password_login(self):
        from datetime import timedelta
        from django.utils import timezone

        for attempt in range(1, 7):
            response = self.login("WrongPassword123!")

            if attempt in (3, 4, 5):
                self.profile.refresh_from_db()
                self.profile.password_login_locked_until = (
                    timezone.now() - timedelta(seconds=1)
                )
                self.profile.save(
                    update_fields=["password_login_locked_until"]
                )

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"],
            "password_login_disabled",
        )
        self.assertTrue(self.profile.password_login_disabled)
        self.assertEqual(self.profile.failed_password_attempts, 6)


class LoginEmailAlertTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="login-alert@example.com",
            username="login-alert",
            mobile_number="01700000005",
            status=UserIdentity.Status.ACTIVE,
            is_active=True,
        )
        self.identity.set_password("SecureTestPass123!")
        self.identity.save(update_fields=["password"])

    def login(self, identifier, password):
        return self.client.post(
            "/api/identity/login/",
            data=json.dumps({
                "identifier": identifier,
                "password": password,
            }),
            content_type="application/json",
        )

    @patch("security.login_email.send_category_email")
    def test_wrong_password_sends_alert_to_saved_email(self, mock_sender):
        mock_sender.return_value = {"sent": 1, "failed": 0}

        response = self.login(
            self.identity.username,
            "WrongPassword123!",
        )

        self.assertEqual(response.status_code, 401)
        mock_sender.assert_called_once()
        self.assertEqual(
            mock_sender.call_args.kwargs["category_code"],
            "security",
        )
        self.assertEqual(
            mock_sender.call_args.kwargs["recipient_list"],
            ["login-alert@example.com"],
        )
        self.assertNotIn(
            "WrongPassword123!",
            mock_sender.call_args.kwargs["message"],
        )

    @patch("security.login_email.send_category_email")
    def test_successful_login_sends_success_alert(self, mock_sender):
        mock_sender.return_value = {"sent": 1, "failed": 0}

        response = self.login(
            self.identity.username,
            "SecureTestPass123!",
        )

        self.assertEqual(response.status_code, 200)
        mock_sender.assert_called_once()
        self.assertEqual(
            mock_sender.call_args.kwargs["recipient_list"],
            ["login-alert@example.com"],
        )

    @patch("security.login_email.send_category_email")
    def test_unknown_identifier_does_not_send_email(self, mock_sender):
        response = self.login(
            "unknown-user@example.com",
            "WrongPassword123!",
        )

        self.assertEqual(response.status_code, 401)
        mock_sender.assert_not_called()

    @patch(
        "security.login_email.send_category_email",
        side_effect=Exception("SMTP unavailable"),
    )
    def test_email_failure_does_not_break_successful_login(self, mock_sender):
        response = self.login(
            self.identity.username,
            "SecureTestPass123!",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())
        mock_sender.assert_called_once()


class ForgotPasswordTests(TestCase):
    def setUp(self):
        from security.models import SecurityProfile, SecurityPreference

        self.identity = UserIdentity.objects.create(
            email="forgot-password@example.com",
            username="forgot-password",
            mobile_number="01700000001",
            status=UserIdentity.Status.ACTIVE,
            is_active=True,
            is_email_verified=True,
        )

        self.profile, _ = SecurityProfile.objects.get_or_create(
            identity=self.identity,
        )
        self.preference, _ = SecurityPreference.objects.get_or_create(
            profile=self.profile,
        )
        self.otp = None

    def capture_otp(self, identity, otp):
        self.otp = otp
        return True

    def start_reset(self):
        with patch(
            "identity.password_reset._send_password_reset_otp",
            side_effect=self.capture_otp,
        ):
            response = self.client.post(
                "/api/identity/forgot-password/",
                data=json.dumps({
                    "identifier": self.identity.username,
                }),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(self.otp)
        return response.json()["challenge_token"]

    def verify_otp(self, challenge_token):
        return self.client.post(
            "/api/identity/verify-otp/",
            data=json.dumps({
                "challenge_token": challenge_token,
                "otp": self.otp,
            }),
            content_type="application/json",
        )

    def test_both_settings_off(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        response = self.verify_otp(self.start_reset())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "reset_password")
        self.assertIn("reset_token", response.json())

    def test_trusted_location_on(self):
        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        response = self.verify_otp(self.start_reset())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "trusted_location")

    def test_two_factor_on(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

        response = self.verify_otp(self.start_reset())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "two_factor")

    def test_trusted_location_enabled_during_reset_flow(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        challenge_token = self.start_reset()

        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        response = self.verify_otp(challenge_token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "trusted_location")

    def test_trusted_location_disabled_during_reset_flow(self):
        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        challenge_token = self.start_reset()

        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        response = self.verify_otp(challenge_token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "reset_password")
        self.assertIn("reset_token", response.json())

    def test_two_factor_enabled_during_reset_flow(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        challenge_token = self.start_reset()

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

        response = self.verify_otp(challenge_token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "two_factor")

    def test_two_factor_disabled_during_reset_flow(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

        challenge_token = self.start_reset()

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        response = self.verify_otp(challenge_token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "reset_password")
        self.assertIn("reset_token", response.json())

    def test_trusted_location_enabled_after_reset_token_issued(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        otp_response = self.verify_otp(self.start_reset())
        self.assertEqual(otp_response.status_code, 200)
        self.assertEqual(otp_response.json()["next_step"], "reset_password")

        reset_token = otp_response.json()["reset_token"]

        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        new_password = "AnotherStrongPassword#2026"
        response = self.client.post(
            "/api/identity/reset-password/",
            data=json.dumps({
                "reset_token": reset_token,
                "new_password": new_password,
                "confirm_password": new_password,
            }),
            content_type="application/json",
        )

        self.identity.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "trusted_location")
        self.assertFalse(self.identity.check_password(new_password))

    def test_two_factor_enabled_after_reset_token_issued(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        otp_response = self.verify_otp(self.start_reset())
        self.assertEqual(otp_response.status_code, 200)
        self.assertEqual(otp_response.json()["next_step"], "reset_password")

        reset_token = otp_response.json()["reset_token"]

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

        new_password = "AnotherStrongPassword#2026"
        response = self.client.post(
            "/api/identity/reset-password/",
            data=json.dumps({
                "reset_token": reset_token,
                "new_password": new_password,
                "confirm_password": new_password,
            }),
            content_type="application/json",
        )

        self.identity.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "two_factor")
        self.assertFalse(self.identity.check_password(new_password))

    def test_location_verified_then_requires_current_two_factor(self):
        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

        otp_response = self.verify_otp(self.start_reset())
        self.assertEqual(otp_response.status_code, 200)
        self.assertEqual(otp_response.json()["next_step"], "trusted_location")

        challenge_token = otp_response.json()["challenge_token"]

        with patch(
            "identity.password_reset.verify_trusted_location",
            return_value={
                "verified": True,
                "reason": "trusted_location_match",
            },
        ):
            response = self.client.post(
                "/api/identity/verify-reset-location/",
                data=json.dumps({
                    "challenge_token": challenge_token,
                    "latitude": 23.8103,
                    "longitude": 90.4125,
                    "accuracy_meters": 20,
                }),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "two_factor")

    def test_location_disabled_and_two_factor_enabled_during_location_step(self):
        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        otp_response = self.verify_otp(self.start_reset())
        self.assertEqual(otp_response.status_code, 200)
        self.assertEqual(otp_response.json()["next_step"], "trusted_location")

        challenge_token = otp_response.json()["challenge_token"]

        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

        response = self.client.post(
            "/api/identity/verify-reset-location/",
            data=json.dumps({
                "challenge_token": challenge_token,
                "latitude": 23.8103,
                "longitude": 90.4125,
                "accuracy_meters": 20,
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "two_factor")

    def test_two_factor_verified_then_requires_current_trusted_location(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

        otp_response = self.verify_otp(self.start_reset())
        self.assertEqual(otp_response.status_code, 200)
        self.assertEqual(otp_response.json()["next_step"], "two_factor")

        challenge_token = otp_response.json()["challenge_token"]

        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        with patch(
            "identity.password_reset.consume_recovery_code",
            return_value=True,
        ):
            response = self.client.post(
                "/api/identity/verify-reset-2fa/",
                data=json.dumps({
                    "challenge_token": challenge_token,
                    "method": "recovery_code",
                    "code": "TEST-RECOVERY-CODE",
                }),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "trusted_location")

    def test_both_settings_disabled_during_two_factor_step(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

        otp_response = self.verify_otp(self.start_reset())
        self.assertEqual(otp_response.status_code, 200)
        self.assertEqual(otp_response.json()["next_step"], "two_factor")

        challenge_token = otp_response.json()["challenge_token"]

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        with patch(
            "identity.password_reset.consume_recovery_code",
            return_value=True,
        ):
            response = self.client.post(
                "/api/identity/verify-reset-2fa/",
                data=json.dumps({
                    "challenge_token": challenge_token,
                    "method": "recovery_code",
                    "code": "TEST-RECOVERY-CODE",
                }),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "reset_password")
        self.assertIn("reset_token", response.json())

    def test_successful_password_reset_revokes_sessions_and_sends_alert(self):
        self.preference.trusted_location_enabled = False
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = False
        self.profile.save(update_fields=["two_factor_enabled"])

        otp_response = self.verify_otp(self.start_reset())
        self.assertEqual(otp_response.status_code, 200)
        self.assertEqual(otp_response.json()["next_step"], "reset_password")

        reset_token = otp_response.json()["reset_token"]
        old_token_version = self.profile.token_version
        new_password = "AnotherStrongPassword#2026"

        with patch(
            "identity.password_reset.send_password_change_alert"
        ) as alert_mock:
            response = self.client.post(
                "/api/identity/reset-password/",
                data=json.dumps({
                    "reset_token": reset_token,
                    "new_password": new_password,
                    "confirm_password": new_password,
                }),
                content_type="application/json",
            )

        self.identity.refresh_from_db()
        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertIn("Password reset successfully", response.json()["message"])
        self.assertTrue(self.identity.check_password(new_password))
        self.assertEqual(self.profile.token_version, old_token_version + 1)
        self.assertIsNotNone(self.profile.password_changed_at)
        alert_mock.assert_called_once()

    def test_both_settings_on(self):
        self.preference.trusted_location_enabled = True
        self.preference.save(update_fields=["trusted_location_enabled"])

        self.profile.two_factor_enabled = True
        self.profile.save(update_fields=["two_factor_enabled"])

        response = self.verify_otp(self.start_reset())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_step"], "trusted_location")

    def test_email_otp_locks_after_three_incorrect_attempts(self):
        challenge_token = self.start_reset()

        for attempt in range(1, 4):
            response = self.client.post(
                "/api/identity/verify-otp/",
                data=json.dumps({
                    "challenge_token": challenge_token,
                    "otp": "000000",
                }),
                content_type="application/json",
            )

            expected_status = 429 if attempt == 3 else 400
            self.assertEqual(response.status_code, expected_status)

            record = PasswordResetOTP.objects.get(identity=self.identity)
            record.refresh_from_db()
            self.assertEqual(record.failed_attempts, attempt)

        self.assertIsNotNone(record.locked_until)
        self.assertGreater(record.locked_until, timezone.now())
        self.assertLessEqual(
            record.locked_until,
            timezone.now() + timedelta(minutes=2, seconds=5),
        )

    def test_email_otp_lockout_blocks_correct_otp(self):
        challenge_token = self.start_reset()

        for _ in range(3):
            self.client.post(
                "/api/identity/verify-otp/",
                data=json.dumps({
                    "challenge_token": challenge_token,
                    "otp": "000000",
                }),
                content_type="application/json",
            )

        response = self.verify_otp(challenge_token)

        self.assertEqual(response.status_code, 429)

    def test_forgot_password_request_cannot_bypass_active_otp_lockout(self):
        challenge_token = self.start_reset()

        for _ in range(3):
            self.client.post(
                "/api/identity/verify-otp/",
                data=json.dumps({
                    "challenge_token": challenge_token,
                    "otp": "000000",
                }),
                content_type="application/json",
            )

        with patch(
            "identity.password_reset._send_password_reset_otp"
        ) as send_mock:
            response = self.client.post(
                "/api/identity/forgot-password/",
                data=json.dumps({
                    "identifier": self.identity.username,
                }),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        send_mock.assert_not_called()
        self.assertEqual(
            PasswordResetOTP.objects.filter(identity=self.identity).count(),
            1,
        )


class PasswordResetEmailDeliveryTests(TestCase):
    def setUp(self):
        from security.models import SecurityProfile
        from .password_reset import _send_password_reset_otp

        self.send_password_reset_otp = _send_password_reset_otp

        self.identity = UserIdentity.objects.create(
            email="reset-primary@example.com",
            username="reset-email-test",
            mobile_number="01700000002",
            status=UserIdentity.Status.ACTIVE,
            is_active=True,
            is_email_verified=True,
        )

        self.profile = SecurityProfile.objects.get(
            identity=self.identity,
        )
        self.profile.recovery_email = "reset-recovery@example.com"
        self.profile.save(update_fields=["recovery_email"])

    @patch("identity.password_reset.send_category_email")
    def test_recovery_email_is_used_when_primary_delivery_fails(
        self,
        mocked_sender,
    ):
        mocked_sender.side_effect = [
            {"sent": 0, "failed": 1},
            {"sent": 1, "failed": 0},
        ]

        result = self.send_password_reset_otp(
            self.identity,
            "123456",
        )

        self.assertTrue(result)
        self.assertEqual(mocked_sender.call_count, 2)

        self.assertEqual(
            mocked_sender.call_args_list[0].kwargs["recipient_list"],
            ["reset-primary@example.com"],
        )
        self.assertEqual(
            mocked_sender.call_args_list[1].kwargs["recipient_list"],
            ["reset-recovery@example.com"],
        )

        for call in mocked_sender.call_args_list:
            self.assertEqual(
                call.kwargs["category_code"],
                "security",
            )

    @patch("identity.password_reset.send_category_email")
    def test_recovery_email_is_not_used_when_primary_succeeds(
        self,
        mocked_sender,
    ):
        mocked_sender.return_value = {"sent": 1, "failed": 0}

        result = self.send_password_reset_otp(
            self.identity,
            "123456",
        )

        self.assertTrue(result)
        mocked_sender.assert_called_once_with(
            category_code="security",
            recipient_list=["reset-primary@example.com"],
            subject="Deepafy Password Reset Verification Code",
            message=mocked_sender.call_args.kwargs["message"],
        )


class CentralSkillLibraryTests(TestCase):

    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="central-skill-one@example.com"
        )
        self.account = PersonalAccount.objects.create(
            identity=self.identity
        )

        self.identity2 = UserIdentity.objects.create(
            email="central-skill-two@example.com"
        )
        self.account2 = PersonalAccount.objects.create(
            identity=self.identity2
        )

        token = RefreshToken.for_user(self.identity)
        token2 = RefreshToken.for_user(self.identity2)

        self.auth = {
            "HTTP_AUTHORIZATION": f"Bearer {token.access_token}"
        }
        self.auth2 = {
            "HTTP_AUTHORIZATION": f"Bearer {token2.access_token}"
        }

        self.url = (
            f"/api/identity/personal-accounts/{self.account.id}/skills/"
        )
        self.url2 = (
            f"/api/identity/personal-accounts/{self.account2.id}/skills/"
        )

    def test_create_new_skill(self):
        response = self.client.post(
            self.url,
            data={
                "name": "Quality Control",
                "level": "expert",
                "experience_years": 8,
                "description": "Garments inspection",
            },
            content_type="application/json",
            **self.auth,
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["level"], "expert")
        self.assertEqual(response.json()["experience_years"], 8)
        self.assertEqual(
            Skill.objects.filter(name="Quality Control").count(), 1
        )

    def test_reuse_skill_between_accounts(self):
        first = self.client.post(
            self.url,
            data={"name": "Quality Control"},
            content_type="application/json",
            **self.auth,
        )

        second = self.client.post(
            self.url2,
            data={"name": "quality control"},
            content_type="application/json",
            **self.auth2,
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(
            first.json()["skill_id"],
            second.json()["skill_id"],
        )
        self.assertEqual(Skill.objects.count(), 1)

    def test_duplicate_personal_skill_rejected(self):
        for name in ["Quality Control", "quality control"]:
            response = self.client.post(
                self.url,
                data={"name": name},
                content_type="application/json",
                **self.auth,
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.account.personal_skills.count(), 1)

    def test_empty_skill_rejected(self):
        response = self.client.post(
            self.url,
            data={"name": "   "},
            content_type="application/json",
            **self.auth,
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Skill.objects.count(), 0)

    def test_update_personal_skill(self):
        created = self.client.post(
            self.url,
            data={"name": "Quality Control"},
            content_type="application/json",
            **self.auth,
        )

        response = self.client.patch(
            f"{self.url}{created.json()['id']}/",
            data={
                "level": "advanced",
                "experience_years": 5,
            },
            content_type="application/json",
            **self.auth,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["level"], "advanced")
        self.assertEqual(response.json()["experience_years"], 5)

    def test_delete_keeps_central_skill(self):
        created = self.client.post(
            self.url,
            data={"name": "Quality Control"},
            content_type="application/json",
            **self.auth,
        )

        response = self.client.delete(
            f"{self.url}{created.json()['id']}/",
            **self.auth,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.account.personal_skills.count(), 0)
        self.assertEqual(Skill.objects.count(), 1)

    def test_autocomplete_search(self):
        Skill.objects.create(name="Quality Control", slug="qc")
        Skill.objects.create(name="Video Editing", slug="video")

        response = self.client.get(
            "/api/identity/skills/?q=quality"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)

    def test_unauthorized_access(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)

    def test_cannot_access_other_account(self):
        response = self.client.get(self.url2, **self.auth)
        self.assertEqual(response.status_code, 403)


class FreeTimeActivityAPITests(TestCase):

    def setUp(self):
        from identity.models import (
            FreeTimeActivity,
            PersonalFreeTimeActivity,
        )

        self.Activity = FreeTimeActivity
        self.PersonalActivity = PersonalFreeTimeActivity

        self.identity = UserIdentity.objects.create(
            email="free-time-one@example.com"
        )

        self.account = PersonalAccount.objects.create(
            identity=self.identity
        )

        self.identity2 = UserIdentity.objects.create(
            email="free-time-two@example.com"
        )

        self.account2 = PersonalAccount.objects.create(
            identity=self.identity2
        )

        token = RefreshToken.for_user(self.identity)
        token2 = RefreshToken.for_user(self.identity2)

        self.auth = {
            "HTTP_AUTHORIZATION": f"Bearer {token.access_token}"
        }

        self.auth2 = {
            "HTTP_AUTHORIZATION": f"Bearer {token2.access_token}"
        }

        self.url = (
            "/api/identity/personal-accounts/"
            f"{self.account.id}/free-time-activities/"
        )

        self.url2 = (
            "/api/identity/personal-accounts/"
            f"{self.account2.id}/free-time-activities/"
        )

        self.search_url = (
            "/api/identity/free-time-activities/"
        )

    def create_activity(
        self,
        name="Reading Books",
        url=None,
        auth=None,
        **extra,
    ):
        return self.client.post(
            url or self.url,
            data={
                "name": name,
                **extra,
            },
            content_type="application/json",
            **(self.auth if auth is None else auth),
        )

    def test_create_activity(self):
        response = self.create_activity(
            frequency="daily",
            description="I enjoy reading.",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["name"], "Reading Books")
        self.assertEqual(response.json()["frequency"], "daily")
        self.assertEqual(self.Activity.objects.count(), 1)
        self.assertEqual(self.PersonalActivity.objects.count(), 1)

    def test_case_insensitive_reuse(self):
        first = self.create_activity()

        second = self.create_activity(
            name="reading books",
            url=self.url2,
            auth=self.auth2,
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(
            first.json()["activity_id"],
            second.json()["activity_id"],
        )
        self.assertEqual(self.Activity.objects.count(), 1)
        self.assertEqual(self.PersonalActivity.objects.count(), 2)

    def test_duplicate_personal_activity(self):
        self.create_activity()

        response = self.create_activity(
            name="reading books"
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.PersonalActivity.objects.count(), 1)

    def test_activity_search(self):
        self.Activity.objects.create(
            name="Reading Books",
            slug="reading-books",
        )

        self.Activity.objects.create(
            name="Reading Newspapers",
            slug="reading-newspapers",
        )

        self.Activity.objects.create(
            name="Watching Movies",
            slug="watching-movies",
        )

        response = self.client.get(
            self.search_url,
            {"q": "reading"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 2)

        names = [
            item["name"]
            for item in response.json()["results"]
        ]

        self.assertEqual(
            names,
            ["Reading Books", "Reading Newspapers"],
        )

    def test_invalid_frequency(self):
        response = self.create_activity(
            frequency="always"
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.Activity.objects.count(), 0)
        self.assertEqual(self.PersonalActivity.objects.count(), 0)

    def test_update_description(self):
        created = self.create_activity()

        response = self.client.patch(
            f"{self.url}{created.json()['id']}/",
            data={
                "frequency": "frequently",
                "description": "Updated description",
                "display_order": 3,
            },
            content_type="application/json",
            **self.auth,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["description"],
            "Updated description",
        )
        self.assertEqual(
            response.json()["frequency"],
            "frequently",
        )
        self.assertEqual(
            response.json()["display_order"],
            3,
        )

    def test_delete_personal_activity(self):
        created = self.create_activity()

        response = self.client.delete(
            f"{self.url}{created.json()['id']}/",
            **self.auth,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.PersonalActivity.objects.count(), 0)

    def test_delete_keeps_central_library(self):
        created = self.create_activity()

        activity_id = created.json()["activity_id"]

        self.client.delete(
            f"{self.url}{created.json()['id']}/",
            **self.auth,
        )

        self.assertTrue(
            self.Activity.objects.filter(id=activity_id).exists()
        )

    def test_unauthorized_access(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)

    def test_cross_account_permission(self):
        created = self.create_activity()

        response = self.client.patch(
            f"{self.url}{created.json()['id']}/",
            data={"frequency": "rarely"},
            content_type="application/json",
            **self.auth2,
        )

        self.assertEqual(response.status_code, 403)

        response = self.client.delete(
            f"{self.url}{created.json()['id']}/",
            **self.auth2,
        )

        self.assertEqual(response.status_code, 403)

    def test_public_profile_activity_list(self):
        self.account.username = "free-time-public-test"
        self.account.is_active = True
        self.account.save()

        self.create_activity()

        response = self.client.get(
            "/api/identity/personal-accounts/"
            "username/free-time-public-test/"
            "free-time-activities/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(response.json()["results"]),
            1,
        )
        self.assertEqual(
            response.json()["results"][0]["name"],
            "Reading Books",
        )
