from django.apps import apps
from django.test import TestCase

from identity.account_context import (
    AccountContextError,
    resolve_account_for_identity,
)
from identity.models import (
    Connection,
    Follow,
    PersonalAccount,
    UserIdentity,
)
from identity.relationship_service import (
    connection_status,
    create_connection_request,
    create_follow,
    follow_counts,
    is_following,
    remove_follow,
    resolve_relationship_target,
    transition_connection_request,
)
from institution.models import (
    InstitutionProfile,
    InstitutionType,
    InstitutionTypeGroup,
)


class CentralRelationshipServiceTests(TestCase):
    def setUp(self):
        self.owner = self.create_identity("owner")
        self.personal = self.create_personal(self.owner)

        self.other_person = self.create_identity("other_person")
        self.other_personal = self.create_personal(self.other_person)

        self.institution_owner = self.create_identity("institution_owner")
        self.institution = self.create_institution(
            self.institution_owner,
            "Test Institution",
        )

        # Same identity owns both Personal and Institution accounts.
        self.owner_institution = self.create_institution(
            self.owner,
            "Owner Institution",
        )

        self.personal_context = resolve_account_for_identity(
            self.owner, "personal"
        )
        self.other_personal_context = resolve_account_for_identity(
            self.other_person, "personal"
        )
        self.institution_context = resolve_account_for_identity(
            self.institution_owner, "institution"
        )
        self.owner_institution_context = resolve_account_for_identity(
            self.owner, "institution"
        )

    def create_identity(self, suffix):
        return UserIdentity.objects.create(
            email=f"{suffix}@relationship-test.example",
            username=f"rel_{suffix}",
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
            name="Relationship Test Region"
        )
        country, _ = country_model.objects.get_or_create(
            region=region,
            name="Relationship Test Country",
            defaults={"code": "RLT"},
        )

        group, _ = InstitutionTypeGroup.objects.get_or_create(
            name="Relationship Test Group"
        )
        institution_type, _ = InstitutionType.objects.get_or_create(
            group=group,
            name="Relationship Test Type",
        )

        return InstitutionProfile.objects.create(
            identity=identity,
            institution_name=name,
            institution_type=institution_type,
            country=country,
        )

    def test_personal_can_follow_institution(self):
        follow, created = create_follow(
            self.personal_context,
            self.institution_context,
        )

        self.assertTrue(created)
        self.assertEqual(follow.follower, self.owner)
        self.assertEqual(follow.following, self.institution_owner)
        self.assertTrue(
            is_following(
                self.personal_context,
                self.institution_context,
            )
        )

    def test_institution_can_follow_personal(self):
        follow, created = create_follow(
            self.institution_context,
            self.personal_context,
        )

        self.assertTrue(created)
        self.assertTrue(
            is_following(
                self.institution_context,
                self.personal_context,
            )
        )

    def test_duplicate_follow_is_prevented(self):
        first, created_first = create_follow(
            self.personal_context,
            self.institution_context,
        )
        second, created_second = create_follow(
            self.personal_context,
            self.institution_context,
        )

        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Follow.objects.count(), 1)

    def test_follow_counts_and_remove(self):
        create_follow(
            self.personal_context,
            self.institution_context,
        )

        counts = follow_counts(self.personal_context)

        self.assertEqual(counts["following_count"], 1)
        self.assertEqual(counts["followers_count"], 0)

        self.assertTrue(
            remove_follow(
                self.personal_context,
                self.institution_context,
            )
        )
        self.assertFalse(
            is_following(
                self.personal_context,
                self.institution_context,
            )
        )

    def test_same_identity_accounts_cannot_follow_each_other(self):
        with self.assertRaises(AccountContextError):
            create_follow(
                self.personal_context,
                self.owner_institution_context,
            )

    def test_target_resolves_by_username_and_account_type(self):
        result = resolve_relationship_target(
            self.institution_owner.username,
            "institution",
        )

        self.assertEqual(result["account"], self.institution)

    def test_personal_can_request_connection_with_institution(self):
        connection, created, status = create_connection_request(
            self.personal_context,
            self.institution_context,
        )

        self.assertTrue(created)
        self.assertEqual(status, Connection.Status.PENDING)
        self.assertEqual(
            connection.sender_account,
            self.personal,
        )
        self.assertEqual(
            connection.receiver_account,
            self.institution,
        )

    def test_connection_status_and_accept(self):
        connection, created, _ = create_connection_request(
            self.personal_context,
            self.institution_context,
        )
        self.assertTrue(created)

        status = connection_status(
            self.personal_context,
            self.institution_context,
        )
        self.assertEqual(status["status"], "pending_sent")

        updated, result = transition_connection_request(
            self.institution_context,
            connection.pk,
            "accept",
        )

        self.assertEqual(result, Connection.Status.ACCEPTED)
        self.assertEqual(updated.status, Connection.Status.ACCEPTED)

        status = connection_status(
            self.personal_context,
            self.institution_context,
        )
        self.assertEqual(status["status"], "connected")

    def test_same_identity_accounts_cannot_connect(self):
        with self.assertRaises(AccountContextError):
            create_connection_request(
                self.personal_context,
                self.owner_institution_context,
            )

    def test_connection_request_cannot_be_accepted_by_wrong_account(self):
        connection, _, _ = create_connection_request(
            self.personal_context,
            self.institution_context,
        )

        with self.assertRaises(PermissionError):
            transition_connection_request(
                self.other_personal_context,
                connection.pk,
                "accept",
            )

        connection.refresh_from_db()
        self.assertEqual(connection.status, Connection.Status.PENDING)

    def test_connection_request_can_be_declined(self):
        connection, _, _ = create_connection_request(
            self.personal_context,
            self.institution_context,
        )

        updated, result = transition_connection_request(
            self.institution_context,
            connection.pk,
            "decline",
        )

        self.assertEqual(result, Connection.Status.DECLINED)
        self.assertEqual(updated.status, Connection.Status.DECLINED)

    def test_connection_request_can_be_cancelled_by_sender_account(self):
        connection, _, _ = create_connection_request(
            self.personal_context,
            self.institution_context,
        )

        updated, result = transition_connection_request(
            self.personal_context,
            connection.pk,
            "cancel",
        )

        self.assertIsNone(updated)
        self.assertEqual(result, "cancelled")
        self.assertFalse(
            Connection.objects.filter(pk=connection.pk).exists()
        )
