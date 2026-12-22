from django.apps import apps
from django.test import TestCase

from identity.account_context import (
    AccountContextError,
    resolve_account_for_identity,
    resolve_active_account,
)
from identity.models import AccountType, PersonalAccount, UserIdentity
from institution.models import (
    InstitutionProfile,
    InstitutionType,
    InstitutionTypeGroup,
)


class CentralAccountResolverTests(TestCase):
    def setUp(self):
        self.identity = UserIdentity.objects.create(
            email="resolver-owner@example.com",
            username="resolver_owner",
        )

        self.personal_account = PersonalAccount.objects.create(
            identity=self.identity,
            display_name="Resolver Owner",
            username="resolver_owner",
        )

        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(
            name="Resolver Test Region"
        )
        country = country_model.objects.create(
            region=region,
            name="Resolver Test Country",
            code="RSL",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Resolver Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Resolver Test Institution Type",
        )

        self.institution_identity = UserIdentity.objects.create(
            email="resolver-institution@example.com",
            username="resolver_institution",
        )

        self.institution = InstitutionProfile.objects.create(
            identity=self.institution_identity,
            institution_name="Resolver Test Institution",
            institution_type=institution_type,
            country=country,
        )

    def test_personal_account_resolves(self):
        result = resolve_account_for_identity(
            self.identity,
            AccountType.Type.PERSONAL,
        )

        self.assertEqual(result["account"], self.personal_account)
        self.assertEqual(result["account_type"], "personal")
        self.assertEqual(result["object_id"], str(self.personal_account.pk))
        self.assertEqual(
            result["content_type"].model,
            "personalaccount",
        )

    def test_institution_account_resolves(self):
        result = resolve_account_for_identity(
            self.institution_identity,
            AccountType.Type.INSTITUTION,
        )

        self.assertEqual(result["account"], self.institution)
        self.assertEqual(result["account_type"], "institution")
        self.assertEqual(
            result["content_type"].model,
            "institutionprofile",
        )

    def test_legacy_professional_resolves_to_personal_account(self):
        result = resolve_account_for_identity(
            self.identity,
            AccountType.Type.PROFESSIONAL,
        )

        self.assertEqual(result["account"], self.personal_account)
        self.assertEqual(result["account_type"], "personal")
        self.assertEqual(result["requested_account_type"], "professional")

    def test_inactive_personal_account_is_rejected(self):
        self.personal_account.is_active = False
        self.personal_account.save(update_fields=["is_active"])

        with self.assertRaises(AccountContextError):
            resolve_account_for_identity(
                self.identity,
                AccountType.Type.PERSONAL,
            )

    def test_missing_personal_account_is_rejected(self):
        identity_without_account = UserIdentity.objects.create(
            email="resolver-missing@example.com",
            username="resolver_missing",
        )

        with self.assertRaises(AccountContextError):
            resolve_account_for_identity(
                identity_without_account,
                AccountType.Type.PERSONAL,
            )

    def test_company_account_is_rejected(self):
        with self.assertRaises(AccountContextError):
            resolve_account_for_identity(
                self.identity,
                AccountType.Type.COMPANY,
            )

    def test_unsupported_account_type_is_rejected(self):
        with self.assertRaises(AccountContextError):
            resolve_account_for_identity(
                self.identity,
                "unknown",
            )

    def test_none_identity_is_rejected(self):
        with self.assertRaises(AccountContextError):
            resolve_account_for_identity(
                None,
                AccountType.Type.PERSONAL,
            )

    def test_active_account_resolves_from_workspace(self):
        AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )

        from django.test import RequestFactory

        request = RequestFactory().get("/test/")
        request.authenticated_identity = self.identity

        result = resolve_active_account(request)

        self.assertEqual(result["account"], self.personal_account)
        self.assertEqual(result["workspace_type"], "personal")
        self.assertEqual(result["account_type"], "personal")
