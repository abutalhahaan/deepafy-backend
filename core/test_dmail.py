from django.test import TestCase
from rest_framework.test import APIClient

from identity.models import AccountType, UserIdentity
from notifications.models import Notification

from core.models import Dmail, DmailMailbox


class DmailSendInboxTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.sender = UserIdentity.objects.create(
            first_name="Test",
            last_name="Sender",
            username="test_sender",
            email="test_sender@example.com",
            is_active=True,
        )
        self.sender.set_password("TestPassword123!")
        self.sender.save()

        self.receiver = UserIdentity.objects.create(
            first_name="Test",
            last_name="Receiver",
            username="test_receiver",
            email="test_receiver@example.com",
            is_active=True,
        )
        self.receiver.set_password("TestPassword123!")
        self.receiver.save()

        AccountType.objects.create(
            identity=self.sender,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )

        AccountType.objects.create(
            identity=self.receiver,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )

    def test_send_dmail_creates_sent_inbox_and_notification(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        access_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        response = self.client.post(
            "/api/core/messaging/send/",
            {
                "receiver": "test_receiver",
                "subject": "Test Dmail",
                "body": "This is a test Dmail.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

        dmail = Dmail.objects.get(
            sender=self.sender,
            receiver=self.receiver,
        )

        self.assertEqual(dmail.subject, "Test Dmail")
        self.assertEqual(dmail.body, "This is a test Dmail.")

        sender_mailbox = DmailMailbox.objects.get(
            dmail=dmail,
            user=self.sender,
        )

        receiver_mailbox = DmailMailbox.objects.get(
            dmail=dmail,
            user=self.receiver,
        )

        self.assertEqual(sender_mailbox.folder, "sent")
        self.assertTrue(sender_mailbox.is_read)

        self.assertEqual(receiver_mailbox.folder, "inbox")
        self.assertFalse(receiver_mailbox.is_read)

        notification = Notification.objects.get(
            user=self.receiver,
            notification_type="new_dmail",
        )

        self.assertEqual(notification.category, "message")
        self.assertEqual(notification.source, "dmail")
        self.assertFalse(notification.is_read)

    def test_self_dmail_is_rejected(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        access_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        response = self.client.post(
            "/api/core/messaging/send/",
            {
                "receiver": "test_sender",
                "subject": "Self test",
                "body": "This should fail.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Dmail.objects.count(), 0)

    def test_inbox_returns_received_dmail(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        access_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        send_response = self.client.post(
            "/api/core/messaging/send/",
            {
                "receiver": "test_receiver",
                "subject": "Inbox test",
                "body": "Inbox body.",
            },
            format="json",
        )

        self.assertEqual(send_response.status_code, 201)

        receiver_login = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_receiver",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(receiver_login.status_code, 200)

        receiver_token = receiver_login.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {receiver_token}"
        )

        response = self.client.get("/api/core/messaging/inbox/")

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertTrue(data["success"])
        self.assertEqual(data["folder"], "inbox")
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["messages"][0]["subject"], "Inbox test")
        self.assertFalse(data["messages"][0]["is_read"])


    def test_sent_returns_sent_dmail(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        access_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        send_response = self.client.post(
            "/api/core/messaging/send/",
            {
                "receiver": "test_receiver",
                "subject": "Sent test",
                "body": "Sent mailbox test.",
            },
            format="json",
        )

        self.assertEqual(send_response.status_code, 201)

        response = self.client.get("/api/core/messaging/sent/")

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertTrue(data["success"])
        self.assertEqual(data["folder"], "sent")
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["messages"][0]["subject"], "Sent test")
        self.assertEqual(
            data["messages"][0]["receiver_username"],
            "test_receiver",
        )


    def test_save_dmail_draft(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        access_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        response = self.client.post(
            "/api/core/messaging/draft/save/",
            {
                "receiver": "test_receiver",
                "subject": "Draft test",
                "body": "This is a draft.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

        data = response.json()

        self.assertTrue(data["success"])
        self.assertEqual(data["message"], "Draft saved successfully.")
        self.assertEqual(data["draft"]["receiver"], "test_receiver")
        self.assertEqual(data["draft"]["subject"], "Draft test")
        self.assertEqual(data["draft"]["body"], "This is a draft.")

        dmail = Dmail.objects.get(
            sender=self.sender,
            receiver=self.receiver,
        )

        self.assertEqual(dmail.subject, "Draft test")
        self.assertEqual(dmail.body, "This is a draft.")

        mailbox = DmailMailbox.objects.get(
            dmail=dmail,
            user=self.sender,
        )

        self.assertEqual(mailbox.folder, "draft")
        self.assertTrue(mailbox.is_read)


    def test_draft_list_returns_saved_draft(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        access_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        save_response = self.client.post(
            "/api/core/messaging/draft/save/",
            {
                "receiver": "test_receiver",
                "subject": "Draft list test",
                "body": "Draft list body.",
            },
            format="json",
        )

        self.assertEqual(save_response.status_code, 201)

        response = self.client.get(
            "/api/core/messaging/draft/"
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertTrue(data["success"])
        self.assertEqual(data["folder"], "draft")
        self.assertEqual(data["count"], 1)
        self.assertEqual(
            data["drafts"][0]["receiver_username"],
            "test_receiver",
        )
        self.assertEqual(
            data["drafts"][0]["subject"],
            "Draft list test",
        )
        self.assertEqual(
            data["drafts"][0]["body"],
            "Draft list body.",
        )


    def test_update_dmail_draft(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        access_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        save_response = self.client.post(
            "/api/core/messaging/draft/save/",
            {
                "receiver": "test_receiver",
                "subject": "Original subject",
                "body": "Original body.",
            },
            format="json",
        )

        self.assertEqual(save_response.status_code, 201)

        draft_id = save_response.json()["draft"]["id"]

        response = self.client.patch(
            f"/api/core/messaging/draft/{draft_id}/",
            {
                "receiver": "test_receiver",
                "subject": "Updated subject",
                "body": "Updated body.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertTrue(data["success"])
        self.assertEqual(
            data["message"],
            "Draft updated successfully.",
        )
        self.assertEqual(
            data["draft"]["subject"],
            "Updated subject",
        )
        self.assertEqual(
            data["draft"]["body"],
            "Updated body.",
        )

        dmail = Dmail.objects.get(id=draft_id)

        self.assertEqual(dmail.subject, "Updated subject")
        self.assertEqual(dmail.body, "Updated body.")


    def test_delete_dmail_draft(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        access_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        save_response = self.client.post(
            "/api/core/messaging/draft/save/",
            {
                "receiver": "test_receiver",
                "subject": "Delete test",
                "body": "Delete this draft.",
            },
            format="json",
        )

        self.assertEqual(save_response.status_code, 201)

        draft_id = save_response.json()["draft"]["id"]

        response = self.client.delete(
            f"/api/core/messaging/draft/{draft_id}/delete/"
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertTrue(data["success"])
        self.assertEqual(
            data["message"],
            "Draft deleted successfully.",
        )
        self.assertEqual(data["draft_id"], draft_id)

        self.assertFalse(
            Dmail.objects.filter(id=draft_id).exists()
        )
        self.assertFalse(
            DmailMailbox.objects.filter(
                dmail_id=draft_id
            ).exists()
        )


    def test_send_dmail_draft(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        access_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        save_response = self.client.post(
            "/api/core/messaging/draft/save/",
            {
                "receiver": "test_receiver",
                "subject": "Send draft test",
                "body": "This draft will be sent.",
            },
            format="json",
        )

        self.assertEqual(save_response.status_code, 201)

        draft_id = save_response.json()["draft"]["id"]

        response = self.client.post(
            f"/api/core/messaging/draft/{draft_id}/send/"
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertTrue(data["success"])
        self.assertEqual(
            data["message"],
            "Draft sent successfully.",
        )
        self.assertEqual(
            data["dmail"]["receiver_username"],
            "test_receiver",
        )

        dmail = Dmail.objects.get(id=draft_id)

        sender_mailbox = DmailMailbox.objects.get(
            dmail=dmail,
            user=self.sender,
        )

        receiver_mailbox = DmailMailbox.objects.get(
            dmail=dmail,
            user=self.receiver,
        )

        self.assertEqual(sender_mailbox.folder, "sent")
        self.assertTrue(sender_mailbox.is_read)

        self.assertEqual(receiver_mailbox.folder, "inbox")
        self.assertFalse(receiver_mailbox.is_read)

        notification = Notification.objects.get(
            user=self.receiver,
            notification_type="new_dmail",
        )

        self.assertEqual(notification.category, "message")
        self.assertEqual(notification.source, "dmail")
        self.assertFalse(notification.is_read)


class DmailReplyTests(DmailSendInboxTests):
    def test_reply_creates_message_in_same_thread(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        sender_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {sender_token}"
        )

        send_response = self.client.post(
            "/api/core/messaging/send/",
            {
                "receiver": "test_receiver",
                "subject": "Original message",
                "body": "Original body.",
            },
            format="json",
        )

        self.assertEqual(send_response.status_code, 201)

        original = Dmail.objects.get(
            sender=self.sender,
            receiver=self.receiver,
        )

        receiver_login = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_receiver",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(receiver_login.status_code, 200)

        receiver_token = receiver_login.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {receiver_token}"
        )

        reply_response = self.client.post(
            f"/api/core/messaging/{original.id}/reply/",
            {
                "body": "This is my reply.",
            },
            format="json",
        )

        self.assertEqual(reply_response.status_code, 201)

        reply = Dmail.objects.get(
            sender=self.receiver,
            receiver=self.sender,
            parent=original,
        )

        self.assertEqual(reply.body, "This is my reply.")
        self.assertIsNotNone(reply.thread_id)

        original.refresh_from_db()

        self.assertEqual(reply.thread_id, original.thread_id)

        sender_mailbox = DmailMailbox.objects.get(
            dmail=reply,
            user=self.receiver,
        )

        receiver_mailbox = DmailMailbox.objects.get(
            dmail=reply,
            user=self.sender,
        )

        self.assertEqual(sender_mailbox.folder, "sent")
        self.assertTrue(sender_mailbox.is_read)

        self.assertEqual(receiver_mailbox.folder, "inbox")
        self.assertFalse(receiver_mailbox.is_read)

        notification = Notification.objects.filter(
            user=self.sender,
            notification_type="new_dmail",
        ).latest("created_at")

        self.assertEqual(notification.category, "message")
        self.assertEqual(notification.source, "dmail")


    def test_thread_returns_original_and_replies(self):
        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": "test_sender",
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(login_response.status_code, 200)

        sender_token = login_response.json()["access"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {sender_token}"
        )

        send_response = self.client.post(
            "/api/core/messaging/send/",
            {
                "receiver": self.receiver.username,
                "subject": "Thread subject",
                "body": "Original message",
            },
            format="json",
        )

        self.assertEqual(send_response.status_code, 201)
        original = Dmail.objects.get(
            sender=self.sender,
            receiver=self.receiver,
            subject="Thread subject",
        )

        self.client.force_authenticate(user=self.receiver)

        reply_response = self.client.post(
            f"/api/core/messaging/{original.id}/reply/",
            {
                "body": "First reply",
            },
            format="json",
        )

        self.assertEqual(reply_response.status_code, 201)

        original.refresh_from_db()

        thread_response = self.client.get(
            f"/api/core/messaging/{original.id}/thread/"
        )

        self.assertEqual(thread_response.status_code, 200)
        self.assertTrue(thread_response.data["success"])

        messages = thread_response.data["messages"]

        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0]["id"], original.id)
        self.assertEqual(messages[0]["body"], "Original message")
        self.assertEqual(messages[1]["body"], "First reply")
        self.assertEqual(messages[1]["parent_id"], original.id)
        self.assertEqual(
            messages[0]["thread_id"],
            messages[1]["thread_id"],
        )


from rest_framework_simplejwt.tokens import RefreshToken


class DmailWorkspaceIsolationTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.sender = UserIdentity.objects.create(
            first_name="Workspace",
            last_name="Sender",
            username="workspace_sender",
            email="workspace_sender@example.com",
            is_active=True,
        )
        self.receiver = UserIdentity.objects.create(
            first_name="Workspace",
            last_name="Receiver",
            username="workspace_receiver",
            email="workspace_receiver@example.com",
            is_active=True,
        )

        for identity in (self.sender, self.receiver):
            AccountType.objects.create(
                identity=identity,
                account_type=AccountType.Type.PERSONAL,
                is_primary=True,
                is_active=True,
            )
            AccountType.objects.create(
                identity=identity,
                account_type=AccountType.Type.COMPANY,
                is_primary=False,
                is_active=True,
            )

    def authenticate(self, identity):
        token = RefreshToken.for_user(identity).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def test_company_dmail_is_not_visible_in_personal_inbox(self):
        self.authenticate(self.sender)

        send_response = self.client.post(
            "/api/core/messaging/send/",
            {
                "receiver": self.receiver.username,
                "subject": "Company Workspace Message",
                "body": "Company-only message",
            },
            format="json",
            HTTP_X_DEEPAFY_WORKSPACE="company",
        )

        self.assertEqual(send_response.status_code, 201)

        dmail = Dmail.objects.get(
            sender=self.sender,
            receiver=self.receiver,
            subject="Company Workspace Message",
        )
        self.assertEqual(dmail.account_type, "company")

        self.authenticate(self.receiver)

        company_inbox = self.client.get(
            "/api/core/messaging/inbox/",
            HTTP_X_DEEPAFY_WORKSPACE="company",
        )
        self.assertEqual(company_inbox.status_code, 200)
        self.assertEqual(company_inbox.data["account_type"], "company")
        self.assertIn("Company Workspace Message", str(company_inbox.data))

        personal_inbox = self.client.get(
            "/api/core/messaging/inbox/",
            HTTP_X_DEEPAFY_WORKSPACE="personal",
        )
        self.assertEqual(personal_inbox.status_code, 200)
        self.assertEqual(personal_inbox.data["account_type"], "personal")
        self.assertNotIn("Company Workspace Message", str(personal_inbox.data))

        self.assertTrue(
            AccountType.objects.get(
                identity=self.sender,
                account_type="personal",
            ).is_primary
        )
        self.assertTrue(
            AccountType.objects.get(
                identity=self.receiver,
                account_type="personal",
            ).is_primary
        )


    def test_personal_and_institution_dmail_are_isolated(self):
        personal = UserIdentity.objects.create(
            first_name="Personal",
            last_name="User",
            username="separate_personal",
            email="separate_personal@example.com",
            is_active=True,
        )
        institution = UserIdentity.objects.create(
            first_name="Institution",
            last_name="Account",
            username="separate_institution",
            email="separate_institution@example.com",
            is_active=True,
        )

        AccountType.objects.create(
            identity=personal,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )
        AccountType.objects.create(
            identity=institution,
            account_type=AccountType.Type.INSTITUTION,
            is_primary=True,
            is_active=True,
        )

        self.authenticate(personal)

        send_response = self.client.post(
            "/api/core/messaging/send/",
            {
                "receiver": institution.username,
                "subject": "Personal to Institution",
                "body": "Message for institution inbox.",
            },
            format="json",
            HTTP_X_DEEPAFY_WORKSPACE="personal",
        )

        self.assertEqual(send_response.status_code, 201)

        original = Dmail.objects.get(
            sender=personal,
            receiver=institution,
            subject="Personal to Institution",
        )

        personal_sent = DmailMailbox.objects.get(
            dmail=original,
            user=personal,
        )
        institution_inbox = DmailMailbox.objects.get(
            dmail=original,
            user=institution,
        )

        self.assertEqual(personal_sent.account_type, "personal")
        self.assertEqual(personal_sent.folder, "sent")
        self.assertEqual(institution_inbox.account_type, "institution")
        self.assertEqual(institution_inbox.folder, "inbox")

        self.authenticate(institution)

        institution_inbox_response = self.client.get(
            "/api/core/messaging/inbox/",
            HTTP_X_DEEPAFY_WORKSPACE="institution",
        )
        self.assertEqual(institution_inbox_response.status_code, 200)
        self.assertIn(
            "Personal to Institution",
            str(institution_inbox_response.data),
        )

        institution_personal_inbox = self.client.get(
            "/api/core/messaging/inbox/",
            HTTP_X_DEEPAFY_WORKSPACE="personal",
        )
        self.assertEqual(institution_personal_inbox.status_code, 403)

        reply_response = self.client.post(
            f"/api/core/messaging/{original.id}/reply/",
            {"body": "Institution reply to personal."},
            format="json",
            HTTP_X_DEEPAFY_WORKSPACE="institution",
        )
        self.assertEqual(reply_response.status_code, 201)

        reply = Dmail.objects.get(
            sender=institution,
            receiver=personal,
            parent=original,
        )

        institution_sent = DmailMailbox.objects.get(
            dmail=reply,
            user=institution,
        )
        personal_inbox = DmailMailbox.objects.get(
            dmail=reply,
            user=personal,
        )

        self.assertEqual(institution_sent.account_type, "institution")
        self.assertEqual(institution_sent.folder, "sent")
        self.assertEqual(personal_inbox.account_type, "personal")
        self.assertEqual(personal_inbox.folder, "inbox")

        self.authenticate(personal)

        personal_inbox_response = self.client.get(
            "/api/core/messaging/inbox/",
            HTTP_X_DEEPAFY_WORKSPACE="personal",
        )
        self.assertEqual(personal_inbox_response.status_code, 200)
        self.assertIn(
            "Institution reply to personal.",
            str(personal_inbox_response.data),
        )

        personal_institution_inbox = self.client.get(
            "/api/core/messaging/inbox/",
            HTTP_X_DEEPAFY_WORKSPACE="institution",
        )
        self.assertEqual(personal_institution_inbox.status_code, 403)


class DmailCrossAccountRoutingTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.personal = UserIdentity.objects.create(
            username="routing_personal",
            email="routing_personal@example.com",
            is_active=True,
        )
        self.institution = UserIdentity.objects.create(
            username="routing_institution",
            email="routing_institution@example.com",
            is_active=True,
        )

        for identity in (self.personal, self.institution):
            identity.set_password("TestPassword123!")
            identity.save()

        self.personal_account = AccountType.objects.create(
            identity=self.personal,
            account_type="personal",
            is_primary=True,
            is_active=True,
        )
        self.institution_account = AccountType.objects.create(
            identity=self.institution,
            account_type="institution",
            is_primary=True,
            is_active=True,
        )

    def send_and_verify(self, sender, receiver, sender_type, receiver_type, receiver_account, explicit):
        self.client.credentials()

        login_response = self.client.post(
            "/api/identity/login/",
            {
                "identifier": sender.username,
                "password": "TestPassword123!",
            },
            format="json",
        )

        self.assertEqual(
            login_response.status_code,
            200,
            login_response.json(),
        )

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login_response.json()['access']}"
        )

        payload = {
            "receiver": receiver.username,
            "subject": f"{sender_type} to {receiver_type} explicit={explicit}",
            "body": "Cross-account routing test",
        }

        if explicit:
            payload["receiver_account_type"] = receiver_type

        response = self.client.post(
            "/api/core/messaging/send/",
            payload,
            format="json",
            HTTP_X_DEEPAFY_WORKSPACE=sender_type,
        )

        self.assertEqual(response.status_code, 201, response.data)

        mail = Dmail.objects.get(
            sender=sender,
            receiver=receiver,
            subject=payload["subject"],
        )

        self.assertTrue(
            mail.recipients.filter(recipient_account=receiver_account).exists()
        )

        self.assertTrue(
            DmailMailbox.objects.filter(
                dmail=mail,
                user=receiver,
                account_type=receiver_type,
                folder="inbox",
            ).exists()
        )

        self.assertTrue(
            DmailMailbox.objects.filter(
                dmail=mail,
                user=sender,
                account_type=sender_type,
                folder="sent",
            ).exists()
        )

        self.assertFalse(
            DmailMailbox.objects.filter(
                dmail=mail,
                user=receiver,
                account_type=sender_type,
                folder="inbox",
            ).exists()
        )

    def test_personal_to_institution_automatic(self):
        self.send_and_verify(
            self.personal, self.institution,
            "personal", "institution",
            self.institution_account, False,
        )

    def test_institution_to_personal_automatic(self):
        self.send_and_verify(
            self.institution, self.personal,
            "institution", "personal",
            self.personal_account, False,
        )

    def test_personal_to_institution_explicit(self):
        self.send_and_verify(
            self.personal, self.institution,
            "personal", "institution",
            self.institution_account, True,
        )

    def test_institution_to_personal_explicit(self):
        self.send_and_verify(
            self.institution, self.personal,
            "institution", "personal",
            self.personal_account, True,
        )
