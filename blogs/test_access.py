from django.test import TestCase, RequestFactory
from django.contrib.contenttypes.models import ContentType

from identity.models import AccountType, PersonalAccount, UserIdentity
from institution.models import InstitutionProfile, InstitutionType, InstitutionTypeGroup
from companies.models import Country, Region
from blogs.access import resolve_blog_access


class BlogAccessResolverTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

        self.identity = UserIdentity.objects.create(
            email="access-personal@example.com",
            username="access_personal",
            status=UserIdentity.Status.ACTIVE,
        )

        self.personal_workspace = AccountType.objects.create(
            identity=self.identity,
            account_type=AccountType.Type.PERSONAL,
            is_primary=True,
            is_active=True,
        )

        self.personal = PersonalAccount.objects.create(
            identity=self.identity,
            display_name="Access Personal",
            username="access_personal",
        )

        self.institution_identity = UserIdentity.objects.create(
            email="access-institution@example.com",
            username="access_institution",
            status=UserIdentity.Status.ACTIVE,
        )

        self.institution_workspace = AccountType.objects.create(
            identity=self.institution_identity,
            account_type=AccountType.Type.INSTITUTION,
            is_primary=True,
            is_active=True,
        )

        region = Region.objects.create(name="Access Test Region")
        country = Country.objects.create(
            region=region,
            name="Access Test Country",
            code="ATC",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Access Test Group",
        )

        institution_type = InstitutionType.objects.create(
            group=group,
            name="Access Test Institution Type",
        )

        self.institution = InstitutionProfile.objects.create(
            identity=self.institution_identity,
            institution_name="Access Test Institution",
            institution_type=institution_type,
            country=country,
        )

        self.company_identity = UserIdentity.objects.create(
            email="access-company@example.com",
            username="access_company",
            status=UserIdentity.Status.ACTIVE,
        )

        AccountType.objects.create(
            identity=self.company_identity,
            account_type=AccountType.Type.COMPANY,
            is_primary=True,
            is_active=True,
        )

    def make_request(self, identity, workspace):
        request = self.factory.get(
            "/api/blogs/",
            HTTP_X_DEEPAFY_WORKSPACE=workspace,
        )
        request.authenticated_identity = identity
        return request

    def test_personal_workspace_resolves_personal_owner(self):
        request = self.make_request(self.identity, "personal")

        access, error = resolve_blog_access(request)

        self.assertIsNone(error)
        self.assertEqual(access["account"], self.personal)
        self.assertEqual(access["account_type"], "personal")
        self.assertEqual(
            access["content_type"],
            ContentType.objects.get_for_model(self.personal),
        )
        self.assertEqual(access["owner_object_id"], self.personal.pk)
        self.assertTrue(access["can_edit"])

    def test_institution_workspace_resolves_institution_owner(self):
        request = self.make_request(
            self.institution_identity,
            "institution",
        )

        access, error = resolve_blog_access(request)

        self.assertIsNone(error)
        self.assertEqual(access["account"], self.institution)
        self.assertEqual(access["account_type"], "institution")
        self.assertEqual(
            access["content_type"],
            ContentType.objects.get_for_model(self.institution),
        )
        self.assertEqual(
            access["owner_object_id"],
            self.institution.pk,
        )
        self.assertTrue(access["can_edit"])

    def test_company_workspace_is_rejected(self):
        request = self.make_request(
            self.company_identity,
            "company",
        )

        access, error = resolve_blog_access(request)

        self.assertIsNone(access)
        self.assertEqual(error.status_code, 403)
