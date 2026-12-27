from io import BytesIO

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import (
    Dmail,
    GalleryAttachment,
    Message,
)
from core.services.gallery_attachment import get_attachment_photo
from gallery.models import GalleryMedia, GalleryPrivacy
from identity.models import AccountType, UserIdentity


class GalleryAttachmentTests(TestCase):

    def setUp(self):
        self.client = APIClient()

        self.sender = self.create_identity("gallery_sender")
        self.receiver = self.create_identity("gallery_receiver")
        self.other = self.create_identity("gallery_other")

        self.sender_account = self.create_account(self.sender)
        self.receiver_account = self.create_account(self.receiver)
        self.other_account = self.create_account(self.other)

        login = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "gallery_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login.status_code, 200)

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login.json()['access']}",
            HTTP_X_DEEPAFY_WORKSPACE="personal",
        )

    def create_identity(self, username):
        identity = UserIdentity.objects.create(
            username=username,
            email=f"{username}@example.com",
            is_active=True,
        )
        identity.set_password("TestPassword123!")
        identity.save()
        return identity

    def create_account(self, identity):
        return AccountType.objects.create(
            identity=identity,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )

    def create_photo(self, owner, privacy=GalleryPrivacy.PUBLIC):
        buffer = BytesIO()
        Image.new("RGB", (10, 10), "blue").save(
            buffer,
            format="JPEG",
        )

        return GalleryMedia.objects.create(
            owner=owner,
            file=SimpleUploadedFile(
                "test.jpg",
                buffer.getvalue(),
                content_type="image/jpeg",
            ),
            privacy=privacy,
        )

    def send_message(self, photo_ids):
        return self.client.post(
            "/api/core/messages/send/",
            {
                "receiver": "gallery_receiver",
                "body": "Test gallery attachment",
                "gallery_photo_ids": photo_ids,
                "receiver_account_type": "personal",
            },
            format="json",
        )

    def send_dmail(self, photo_ids):
        return self.client.post(
            "/api/core/messaging/send/",
            {
                "receiver": "gallery_receiver",
                "subject": "Test attachment",
                "body": "Test gallery attachment",
                "gallery_photo_ids": photo_ids,
                "receiver_account_type": "personal",
            },
            format="json",
        )

    def test_message_can_send_public_and_private_photos(self):
        public = self.create_photo(self.sender_account)
        private = self.create_photo(
            self.sender_account,
            GalleryPrivacy.PRIVATE,
        )

        response = self.send_message(
            [public.id, private.id]
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(GalleryAttachment.objects.count(), 2)
        self.assertEqual(Message.objects.count(), 1)

    def test_dmail_can_send_private_photo(self):
        photo = self.create_photo(
            self.sender_account,
            GalleryPrivacy.PRIVATE,
        )

        response = self.send_dmail([photo.id])

        self.assertEqual(response.status_code, 201)
        self.assertEqual(Dmail.objects.count(), 1)
        self.assertTrue(
            GalleryAttachment.objects.filter(
                photo=photo,
                sender_account=self.sender_account,
                recipient_account=self.receiver_account,
                dmail__isnull=False,
            ).exists()
        )

    def test_cannot_send_another_accounts_photo(self):
        photo = self.create_photo(self.other_account)

        response = self.send_message([photo.id])

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Message.objects.exists())
        self.assertFalse(GalleryAttachment.objects.exists())

    def test_invalid_photo_rolls_back_dmail(self):
        response = self.send_dmail([999999])

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Dmail.objects.exists())
        self.assertFalse(GalleryAttachment.objects.exists())

    def attachment_client(self, username, workspace="personal"):
        client = APIClient()

        login = client.post(
            "/api/identity/login/",
            {
                "identifier": username,
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login.status_code, 200)

        client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login.json()['access']}",
            HTTP_X_DEEPAFY_WORKSPACE=workspace,
        )

        return client

    def private_message_attachment(self):
        photo = self.create_photo(
            self.sender_account,
            GalleryPrivacy.PRIVATE,
        )

        self.addCleanup(photo.file.delete, save=False)

        response = self.send_message([photo.id])
        self.assertEqual(response.status_code, 201)

        return GalleryAttachment.objects.get()

    def test_sender_can_open_private_attachment_file(self):
        attachment = self.private_message_attachment()

        response = self.client.get(
            f"/api/core/messaging/attachments/{attachment.id}/file/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertTrue(b"".join(response.streaming_content))
        response.close()

    def test_recipient_can_open_private_attachment_file(self):
        attachment = self.private_message_attachment()

        client = self.attachment_client("gallery_receiver")

        response = client.get(
            f"/api/core/messaging/attachments/{attachment.id}/file/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(b"".join(response.streaming_content))
        response.close()

    def test_other_user_cannot_open_private_attachment_file(self):
        attachment = self.private_message_attachment()

        client = self.attachment_client("gallery_other")

        response = client.get(
            f"/api/core/messaging/attachments/{attachment.id}/file/"
        )

        self.assertEqual(response.status_code, 404)

    def test_wrong_workspace_cannot_open_private_attachment_file(self):
        attachment = self.private_message_attachment()

        AccountType.objects.create(
            identity=self.sender,
            account_type=AccountType.Type.INSTITUTION,
            is_primary=False,
            is_active=True,
        )

        client = self.attachment_client(
            "gallery_sender",
            workspace="institution",
        )

        response = client.get(
            f"/api/core/messaging/attachments/{attachment.id}/file/"
        )

        self.assertEqual(response.status_code, 404)

    def test_only_sender_and_recipient_can_access_attachment(self):
        photo = self.create_photo(
            self.sender_account,
            GalleryPrivacy.PRIVATE,
        )

        self.send_message([photo.id])

        attachment = GalleryAttachment.objects.get()

        self.assertEqual(
            get_attachment_photo(
                attachment.id,
                self.sender_account,
            ),
            photo,
        )

        self.assertEqual(
            get_attachment_photo(
                attachment.id,
                self.receiver_account,
            ),
            photo,
        )

        from django.core.exceptions import PermissionDenied

        with self.assertRaises(PermissionDenied):
            get_attachment_photo(
                attachment.id,
                self.other_account,
            )
