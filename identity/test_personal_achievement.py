from unittest.mock import patch

from django.test import TestCase
from rest_framework_simplejwt.tokens import RefreshToken

from .models import (
    AccountType,
    PersonalAccount,
    PersonalAchievement,
    UserIdentity,
)


class PersonalAchievementPrivacyTests(TestCase):

    def setUp(self):
        self.owner = UserIdentity.objects.create(
            email="achievement-owner@example.com",
        )
        self.owner_account = PersonalAccount.objects.create(
            identity=self.owner,
            username="achievementowner",
        )

        self.viewer = UserIdentity.objects.create(
            email="achievement-viewer@example.com",
        )
        self.viewer_account = PersonalAccount.objects.create(
            identity=self.viewer,
            username="achievementviewer",
        )

        for identity in (self.owner, self.viewer):
            AccountType.objects.get_or_create(
                identity=identity,
                account_type="personal",
                defaults={
                    "is_primary": True,
                    "is_active": True,
                },
            )

        self.public = self.create_achievement("Public", "public")
        self.connections = self.create_achievement(
            "Connections", "connections"
        )
        self.private = self.create_achievement("Private", "private")

        self.url = (
            "/api/identity/personal-accounts/username/"
            "achievementowner/achievements/"
        )

    def create_achievement(self, title, privacy):
        return PersonalAchievement.objects.create(
            personal_account=self.owner_account,
            title=title,
            privacy=privacy,
        )

    def headers(self, identity, workspace="personal"):
        token = RefreshToken.for_user(identity)
        return {
            "HTTP_AUTHORIZATION": f"Bearer {token.access_token}",
            "HTTP_X_DEEPAFY_WORKSPACE": workspace,
        }

    def titles(self, response):
        self.assertEqual(response.status_code, 200)
        return {
            item["title"]
            for item in response.json()["results"]
        }

    def test_anonymous_sees_only_public(self):
        response = self.client.get(self.url)

        self.assertEqual(
            self.titles(response),
            {"Public"},
        )

    def test_owner_sees_all(self):
        response = self.client.get(
            self.url,
            **self.headers(self.owner),
        )

        self.assertEqual(
            self.titles(response),
            {"Public", "Connections", "Private"},
        )

    def test_unconnected_viewer_sees_only_public(self):
        with patch(
            "identity.views.get_account_connection_status",
            return_value={"status": "none"},
        ):
            response = self.client.get(
                self.url,
                **self.headers(self.viewer),
            )

        self.assertEqual(
            self.titles(response),
            {"Public"},
        )

    def test_accepted_connection_sees_connections(self):
        with patch(
            "identity.views.get_account_connection_status",
            return_value={"status": "connected"},
        ):
            response = self.client.get(
                self.url,
                **self.headers(self.viewer),
            )

        self.assertEqual(
            self.titles(response),
            {"Public", "Connections"},
        )

    def test_pending_connection_cannot_see_connections(self):
        with patch(
            "identity.views.get_account_connection_status",
            return_value={"status": "pending"},
        ):
            response = self.client.get(
                self.url,
                **self.headers(self.viewer),
            )

        self.assertEqual(
            self.titles(response),
            {"Public"},
        )

    def test_private_certificate_denied_to_anonymous(self):
        self.private.certificate.name = (
            "personal/achievements/private.jpg"
        )
        self.private.save()

        url = (
            f"/api/identity/personal-accounts/"
            f"{self.owner_account.id}/achievements/"
            f"{self.private.id}/certificate/"
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_inactive_achievement_is_hidden(self):
        self.public.is_active = False
        self.public.save()

        response = self.client.get(self.url)

        self.assertEqual(self.titles(response), set())


    def request_real_connection(self):
        from .models import Connection

        response = self.client.post(
            "/api/identity/connections/accounts/"
            "achievementowner/request/",
            {"target_account_type": "personal"},
            content_type="application/json",
            **self.headers(self.viewer),
        )

        self.assertEqual(response.status_code, 201)

        return Connection.objects.get(
            sender=self.viewer,
            receiver=self.owner,
        )

    def accept_real_connection(self, connection):
        response = self.client.post(
            "/api/identity/connections/accounts/requests/"
            f"{connection.id}/accept/",
            content_type="application/json",
            **self.headers(self.owner),
        )

        self.assertEqual(response.status_code, 200)

        connection.refresh_from_db()
        self.assertEqual(connection.status, "accepted")

    def test_real_pending_and_accepted_connection_visibility(self):
        connection = self.request_real_connection()

        self.assertEqual(connection.status, "pending")

        response = self.client.get(
            self.url,
            **self.headers(self.viewer),
        )

        self.assertEqual(self.titles(response), {"Public"})

        self.accept_real_connection(connection)

        response = self.client.get(
            self.url,
            **self.headers(self.viewer),
        )

        self.assertEqual(
            self.titles(response),
            {"Public", "Connections"},
        )

    def test_protected_certificate_streaming_and_privacy(self):
        from io import BytesIO
        from tempfile import TemporaryDirectory

        from django.core.files.base import ContentFile
        from PIL import Image

        storage = PersonalAchievement._meta.get_field(
            "certificate"
        ).storage

        buffer = BytesIO()
        Image.new("RGB", (400, 200), "white").save(
            buffer,
            format="PNG",
        )
        image_bytes = buffer.getvalue()

        with TemporaryDirectory() as directory:
            with patch.object(storage, "location", directory):

                for item in (
                    self.public,
                    self.connections,
                    self.private,
                ):
                    item.certificate.save(
                        f"{item.id}.png",
                        ContentFile(image_bytes),
                    )

                def certificate_url(item):
                    return (
                        f"/api/identity/personal-accounts/"
                        f"{self.owner_account.id}/achievements/"
                        f"{item.id}/certificate/"
                    )

                # Public certificate
                response = self.client.get(
                    certificate_url(self.public)
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response["Content-Type"],
                    "image/png",
                )
                self.assertEqual(
                    response["Cache-Control"],
                    "private, no-store",
                )
                self.assertEqual(
                    b"".join(response.streaming_content),
                    image_bytes,
                )

                # Private certificate denied
                response = self.client.get(
                    certificate_url(self.private)
                )

                self.assertEqual(response.status_code, 404)

                # Owner can access private certificate
                response = self.client.get(
                    certificate_url(self.private),
                    **self.headers(self.owner),
                )

                self.assertEqual(response.status_code, 200)
                b"".join(response.streaming_content)

                # Pending connection denied
                connection = self.request_real_connection()

                response = self.client.get(
                    certificate_url(self.connections),
                    **self.headers(self.viewer),
                )

                self.assertEqual(response.status_code, 404)

                # Accepted connection allowed
                self.accept_real_connection(connection)

                response = self.client.get(
                    certificate_url(self.connections),
                    **self.headers(self.viewer),
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    b"".join(response.streaming_content),
                    image_bytes,
                )

                # Connection cannot access private certificate
                response = self.client.get(
                    certificate_url(self.private),
                    **self.headers(self.viewer),
                )

                self.assertEqual(response.status_code, 404)

    def test_protected_storage_has_no_public_url(self):
        storage = PersonalAchievement._meta.get_field(
            "certificate"
        ).storage

        with self.assertRaises(NotImplementedError):
            storage.url("personal/achievements/test.png")


    def test_owner_institution_workspace_cannot_see_personal_private_data(self):
        from django.apps import apps
        from institution.models import (
            InstitutionProfile,
            InstitutionType,
            InstitutionTypeGroup,
        )

        country_model = apps.get_model(
            "organization", "Country"
        )

        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(
            name="Achievement Test Region"
        )

        country = country_model.objects.create(
            region=region,
            name="Achievement Test Country",
            code="ATC",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Achievement Test Group"
        )

        institution_type = InstitutionType.objects.create(
            group=group,
            name="Achievement Test Type",
        )

        InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Achievement Test Institution",
            institution_type=institution_type,
            country=country,
        )

        AccountType.objects.get_or_create(
            identity=self.owner,
            account_type="institution",
            defaults={
                "is_primary": False,
                "is_active": True,
            },
        )

        # Personal workspace: all own data
        response = self.client.get(
            self.url,
            **self.headers(self.owner, "personal"),
        )

        self.assertEqual(
            self.titles(response),
            {"Public", "Connections", "Private"},
        )

        # Institution workspace: public only
        response = self.client.get(
            self.url,
            **self.headers(self.owner, "institution"),
        )

        self.assertEqual(
            self.titles(response),
            {"Public"},
        )


    def owner_list_url(self):
        return (
            f"/api/identity/personal-accounts/"
            f"{self.owner_account.id}/achievements/"
        )

    def test_create_achievement(self):
        import json

        response = self.client.post(
            self.owner_list_url(),
            data=json.dumps({
                "title": "Best Employee",
                "category": "Professional",
                "issuing_organization": "Deepafy",
                "achievement_date": "2026-12-25",
                "description": "Excellent performance",
                "privacy": "private",
                "display_order": 1,
            }),
            content_type="application/json",
            **self.headers(self.owner),
        )

        self.assertEqual(response.status_code, 201)

        self.assertTrue(
            PersonalAchievement.objects.filter(
                personal_account=self.owner_account,
                title="Best Employee",
                category="Professional",
                privacy="private",
            ).exists()
        )

    def test_update_achievement(self):
        import json

        response = self.client.patch(
            f"{self.owner_list_url()}{self.private.id}/",
            data=json.dumps({
                "title": "Updated Achievement",
                "privacy": "public",
            }),
            content_type="application/json",
            **self.headers(self.owner),
        )

        self.assertEqual(response.status_code, 200)

        self.private.refresh_from_db()

        self.assertEqual(
            self.private.title,
            "Updated Achievement",
        )

        self.assertEqual(
            self.private.privacy,
            "public",
        )

    def test_soft_delete_achievement(self):
        response = self.client.delete(
            f"{self.owner_list_url()}{self.private.id}/",
            **self.headers(self.owner),
        )

        self.assertEqual(response.status_code, 200)

        self.private.refresh_from_db()

        self.assertFalse(self.private.is_active)

        self.assertTrue(
            PersonalAchievement.objects.filter(
                id=self.private.id
            ).exists()
        )

    def test_other_account_cannot_update_achievement(self):
        import json

        response = self.client.patch(
            f"{self.owner_list_url()}{self.private.id}/",
            data=json.dumps({"title": "Unauthorized"}),
            content_type="application/json",
            **self.headers(self.viewer),
        )

        self.assertIn(response.status_code, (403, 404))

        self.private.refresh_from_db()

        self.assertEqual(self.private.title, "Private")

    def test_achievement_certificate_upload(self):
        from io import BytesIO
        from tempfile import TemporaryDirectory

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        storage = PersonalAchievement._meta.get_field(
            "certificate"
        ).storage

        buffer = BytesIO()

        Image.new("RGB", (1800, 900), "white").save(
            buffer,
            format="JPEG",
        )

        upload = SimpleUploadedFile(
            "certificate.jpg",
            buffer.getvalue(),
            content_type="image/jpeg",
        )

        with TemporaryDirectory() as directory:
            with patch.object(storage, "location", directory):

                response = self.client.post(
                    self.owner_list_url(),
                    {
                        "title": "Certificate Upload",
                        "privacy": "private",
                        "certificate": upload,
                    },
                    **self.headers(self.owner),
                )

                self.assertEqual(response.status_code, 201)

                item = PersonalAchievement.objects.get(
                    personal_account=self.owner_account,
                    title="Certificate Upload",
                )

                self.assertTrue(item.certificate.name)

                self.assertTrue(
                    storage.exists(item.certificate.name)
                )

                with item.certificate.open("rb") as certificate_file:
                    with Image.open(certificate_file) as image:
                        self.assertEqual(
                            image.size,
                            (1800, 900),
                        )
