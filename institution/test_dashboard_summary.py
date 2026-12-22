from django.test import SimpleTestCase
from rest_framework.test import APIClient
from django.urls import reverse


class InstitutionDashboardSummaryTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.url = reverse("institution-dashboard-summary")

    def test_requires_authentication(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)

    def test_only_get_is_allowed(self):
        self.client.force_authenticate(user=type(
            "TestUser",
            (),
            {"is_authenticated": True, "is_active": True},
        )())
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, 405)


from datetime import date, timedelta

from django.apps import apps

from django.contrib.contenttypes.models import ContentType
from activity.models import Activity, ActivityLike, ActivityComment
from django.utils import timezone
from rest_framework.test import APITestCase

from identity.models import UserIdentity
from .models import (
    Department,
    InstitutionAcademicSession,
    InstitutionAttendanceSettings,
    InstitutionDepartmentAdmin,
    InstitutionDepartmentSettings,
    InstitutionProfile,
    InstitutionType,
    InstitutionTypeGroup,
    Student,
    StudentAttendance,
    StudentEnrollment,
    InstitutionStaffService,
    InstitutionStaffAttendance,
    UnclaimedPerson,
)


class InstitutionDashboardSummaryIntegrationTests(APITestCase):
    def setUp(self):
        self.url = reverse("institution-dashboard-summary")

        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(
            name="Dashboard Test Region"
        )
        country = country_model.objects.create(
            region=region,
            name="Dashboard Test Country",
            code="DTC",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Dashboard Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Dashboard Test Type",
        )

        self.owner = UserIdentity.objects.create(
            email="dashboard-owner@test.local",
            username="dashboard_owner",
        )
        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Dashboard Test Institution",
            institution_type=institution_type,
            country=country,
        )

        self.department_a = Department.objects.create(
            name="Dashboard Test Department A",
            code="DTA",
        )
        self.department_b = Department.objects.create(
            name="Dashboard Test Department B",
            code="DTB",
        )
        self.institution.departments.add(
            self.department_a,
            self.department_b,
        )

        InstitutionAttendanceSettings.objects.create(
            institution=self.institution,
            weekly_holidays=[],
        )

    def create_current_session(self):
        return InstitutionAcademicSession.objects.create(
            institution=self.institution,
            name="Dashboard Test Session",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
            status="ACTIVE",
            is_current=True,
            is_active=True,
        )

    def create_enrollment(self, session, student_id, department=None):
        student = Student.objects.create(
            global_student_id=student_id,
            name=f"Dashboard Student {student_id}",
        )
        return StudentEnrollment.objects.create(
            student=student,
            institution=self.institution,
            academic_session=session,
            class_name="Grade 1",
            department=department,
            status=StudentEnrollment.STATUS_RUNNING,
        )

    def test_owner_sees_running_students_and_today_attendance(self):
        session = self.create_current_session()
        enrollment_a = self.create_enrollment(
            session, "DASH-000001"
        )
        enrollment_b = self.create_enrollment(
            session, "DASH-000002"
        )

        StudentAttendance.objects.create(
            enrollment=enrollment_a,
            date=timezone.localdate(),
            status="A",
        )

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["role"], "OWNER")

        dashboard = response.data["dashboards"][0]
        self.assertEqual(dashboard["academic_session"]["status"], "SET")
        self.assertEqual(dashboard["counts"]["students"], 2)
        self.assertEqual(
            dashboard["attendance_today"]["students"],
            {
                "present": 1,
                "absent": 1,
                "leave": 0,
                "holiday": False,
            },
        )

    def test_department_admin_only_sees_assigned_departments(self):
        session = self.create_current_session()
        self.create_enrollment(
            session, "DASH-000011", self.department_a
        )
        self.create_enrollment(
            session, "DASH-000012", self.department_b
        )

        admin = UserIdentity.objects.create(
            email="dashboard-admin@test.local",
            username="dashboard_admin",
        )

        for department in (self.department_a, self.department_b):
            InstitutionDepartmentAdmin.objects.create(
                institution=self.institution,
                department=department,
                identity=admin,
                is_active=True,
            )
            InstitutionDepartmentSettings.objects.create(
                institution=self.institution,
                department=department,
                can_manage_students=True,
            )

        self.client.force_authenticate(user=admin)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["role"], "DEPARTMENT_ADMIN")
        self.assertEqual(len(response.data["dashboards"]), 2)

        returned_departments = {
            item["scope"]["department"]["id"]: item
            for item in response.data["dashboards"]
        }

        self.assertEqual(
            set(returned_departments),
            {self.department_a.id, self.department_b.id},
        )
        self.assertEqual(
            returned_departments[self.department_a.id]["counts"]["students"],
            1,
        )
        self.assertEqual(
            returned_departments[self.department_b.id]["counts"]["students"],
            1,
        )

    def test_owner_without_current_session_gets_not_set(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        dashboard = response.data["dashboards"][0]

        self.assertEqual(
            dashboard["academic_session"]["status"],
            "NOT_SET",
        )
        self.assertIsNone(dashboard["counts"]["students"])


    def test_multiple_current_sessions_are_not_selected(self):
        self.create_current_session()
        InstitutionAcademicSession.objects.create(
            institution=self.institution,
            name="Second Current Session",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
            status="ACTIVE",
            is_current=True,
            is_active=True,
        )

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        dashboard = response.data["dashboards"][0]
        self.assertEqual(
            dashboard["academic_session"]["status"],
            "MULTIPLE_CURRENT_SESSIONS",
        )
        self.assertIsNone(dashboard["academic_session"]["id"])
        self.assertIsNone(dashboard["counts"]["students"])

    def test_student_holiday_attendance_is_zero(self):
        session = self.create_current_session()
        self.create_enrollment(session, "DASH-000021")
        today = timezone.localdate()

        from .models import InstitutionHoliday
        InstitutionHoliday.objects.create(
            institution=self.institution,
            academic_session=session,
            name="Dashboard Test Holiday",
            from_date=today,
            to_date=today,
            is_active=True,
        )

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        attendance = response.data["dashboards"][0]["attendance_today"]["students"]
        self.assertEqual(
            attendance,
            {
                "present": 0,
                "absent": 0,
                "leave": 0,
                "holiday": True,
            },
        )

    def test_department_admin_without_permissions_gets_no_counts(self):
        session = self.create_current_session()
        self.create_enrollment(
            session, "DASH-000031", self.department_a
        )

        admin = UserIdentity.objects.create(
            email="dashboard-no-permission@test.local",
            username="dashboard_no_permission",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=self.department_a,
            identity=admin,
            is_active=True,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=self.department_a,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        dashboard = response.data["dashboards"][0]

        self.assertIsNone(dashboard["counts"]["students"])
        self.assertIsNone(dashboard["counts"]["teachers_staff"])
        self.assertIsNone(dashboard["attendance_today"]["students"])
        self.assertIsNone(dashboard["attendance_today"]["teachers_staff"])
        self.assertFalse(dashboard["permissions"]["can_manage_students"])
        self.assertFalse(dashboard["permissions"]["can_manage_attendance"])

    def test_identity_without_department_assignment_gets_empty_dashboards(self):
        identity = UserIdentity.objects.create(
            email="dashboard-unassigned@test.local",
            username="dashboard_unassigned",
        )

        self.client.force_authenticate(user=identity)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["role"], "DEPARTMENT_ADMIN")
        self.assertEqual(response.data["dashboards"], [])

    def test_inactive_department_assignment_is_excluded(self):
        admin = UserIdentity.objects.create(
            email="dashboard-inactive-assignment@test.local",
            username="dashboard_inactive_assignment",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=self.department_a,
            identity=admin,
            is_active=False,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["dashboards"], [])

    def test_inactive_department_is_excluded(self):
        admin = UserIdentity.objects.create(
            email="dashboard-inactive-department@test.local",
            username="dashboard_inactive_department",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=self.department_a,
            identity=admin,
            is_active=True,
        )
        self.department_a.is_active = False
        self.department_a.save(update_fields=["is_active"])

        self.client.force_authenticate(user=admin)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["dashboards"], [])

    def test_inactive_institution_is_excluded(self):
        self.institution.is_active = False
        self.institution.save(update_fields=["is_active"])

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["dashboards"], [])

    def test_owner_sees_both_staff_sources_and_attendance_defaults(self):
        today = timezone.localdate()

        staff_identity_a = UserIdentity.objects.create(
            email="dashboard-staff-a@test.local",
            username="dashboard_staff_a",
        )
        staff_identity_b = UserIdentity.objects.create(
            email="dashboard-staff-b@test.local",
            username="dashboard_staff_b",
        )

        staff_a = InstitutionStaffService.objects.create(
            institution=self.institution,
            identity=staff_identity_a,
            designation="Teacher",
            joining_date=date(2020, 1, 1),
            status=InstitutionStaffService.STATUS_RUNNING,
            is_active=True,
        )
        InstitutionStaffService.objects.create(
            institution=self.institution,
            identity=staff_identity_b,
            designation="Teacher",
            joining_date=date(2021, 1, 1),
            status=InstitutionStaffService.STATUS_RUNNING,
            is_active=True,
        )

        manual_staff = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Dashboard Manual Staff",
            designation="Staff",
            joining_date=date(2022, 1, 1),
            status=UnclaimedPerson.STATUS_RUNNING,
            is_active=True,
        )

        InstitutionStaffAttendance.objects.create(
            staff_service=staff_a,
            date=today,
            status="A",
        )
        InstitutionStaffAttendance.objects.create(
            unclaimed_person=manual_staff,
            date=today,
            status="L",
        )

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)

        dashboard = response.data["dashboards"][0]
        self.assertEqual(dashboard["counts"]["teachers_staff"], 3)
        self.assertEqual(
            dashboard["attendance_today"]["teachers_staff"],
            {
                "present": 1,
                "absent": 1,
                "leave": 1,
                "holiday": False,
            },
        )


    def test_owner_sees_real_engagement_totals_and_rankings(self):
        identity_ct = ContentType.objects.get_for_model(UserIdentity)

        post_one = Activity.objects.create(
            publisher_content_type=ContentType.objects.get_for_model(
                self.institution, for_concrete_model=False
            ),
            publisher_object_id=str(self.institution.pk),
            created_by=self.owner,
            category="education",
            activity_type="post",
            content="Most liked institution post",
            is_published=True,
        )
        post_two = Activity.objects.create(
            publisher_content_type=ContentType.objects.get_for_model(
                self.institution, for_concrete_model=False
            ),
            publisher_object_id=str(self.institution.pk),
            created_by=self.owner,
            category="education",
            activity_type="post",
            content="Most commented and shared institution post",
            is_published=True,
        )

        actors = [
            UserIdentity.objects.create(
                email=f"dashboard-engagement-{i}@test.local",
                username=f"dashboard_engagement_{i}",
            )
            for i in range(1, 5)
        ]

        for actor in actors[:3]:
            ActivityLike.objects.create(
                activity=post_one,
                actor_content_type=identity_ct,
                actor_object_id=str(actor.pk),
                created_by=actor,
            )

        ActivityLike.objects.create(
            activity=post_two,
            actor_content_type=identity_ct,
            actor_object_id=str(actors[3].pk),
            created_by=actors[3],
        )

        ActivityComment.objects.create(
            activity=post_one,
            actor_content_type=identity_ct,
            actor_object_id=str(actors[0].pk),
            created_by=actors[0],
            content="Comment on first post",
        )

        for actor in actors[1:3]:
            ActivityComment.objects.create(
                activity=post_two,
                actor_content_type=identity_ct,
                actor_object_id=str(actor.pk),
                created_by=actor,
                content="Comment on second post",
            )

        for actor in actors[1:3]:
            Activity.objects.create(
                publisher_content_type=identity_ct,
                publisher_object_id=str(actor.pk),
                created_by=actor,
                shared_from=post_two,
                category="personal",
                activity_type="share",
                content="Shared institution post",
                is_published=True,
            )

        Activity.objects.create(
            publisher_content_type=identity_ct,
            publisher_object_id=str(actors[3].pk),
            created_by=actors[3],
            shared_from=post_one,
            category="personal",
            activity_type="share",
            content="Unpublished share",
            is_published=False,
        )

        Activity.objects.create(
            publisher_content_type=ContentType.objects.get_for_model(
                self.institution, for_concrete_model=False
            ),
            publisher_object_id=str(self.institution.pk),
            created_by=self.owner,
            category="education",
            activity_type="post",
            content="Unpublished institution post",
            is_published=False,
        )

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        engagement = response.data["dashboards"][0]["engagement"]

        self.assertEqual(
            engagement["totals"],
            {"likes": 4, "comments": 3, "shares": 2},
        )
        self.assertEqual(
            engagement["most_liked"][0]["id"], post_one.id
        )
        self.assertEqual(
            engagement["most_commented"][0]["id"], post_two.id
        )
        self.assertEqual(
            engagement["most_shared"][0]["id"], post_two.id
        )
        self.assertEqual(
            engagement["most_liked"][0]["like_count"], 3
        )
        self.assertEqual(
            engagement["most_commented"][0]["comment_count"], 2
        )
        self.assertEqual(
            engagement["most_shared"][0]["share_count"], 2
        )
        self.assertEqual(
            len(engagement["most_liked"]), 2
        )

    def test_department_admin_does_not_receive_engagement_data(self):
        admin = UserIdentity.objects.create(
            email="dashboard-engagement-admin@test.local",
            username="dashboard_engagement_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=self.department_a,
            identity=admin,
            is_active=True,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["role"], "DEPARTMENT_ADMIN")
        self.assertIsNone(
            response.data["dashboards"][0]["engagement"]
        )


    def test_engagement_period_filters_interactions_and_returns_trend(self):
        institution_ct = ContentType.objects.get_for_model(
            self.institution, for_concrete_model=False
        )
        identity_ct = ContentType.objects.get_for_model(UserIdentity)

        post = Activity.objects.create(
            publisher_content_type=institution_ct,
            publisher_object_id=str(self.institution.pk),
            created_by=self.owner,
            category="education",
            activity_type="post",
            content="Period filter test post",
            is_published=True,
        )

        actors = [
            UserIdentity.objects.create(
                email=f"period-test-{i}@test.local",
                username=f"period_test_{i}",
            )
            for i in range(2)
        ]

        old_time = timezone.now() - timedelta(days=40)

        old_like = ActivityLike.objects.create(
            activity=post,
            actor_content_type=identity_ct,
            actor_object_id=str(actors[0].pk),
            created_by=actors[0],
        )
        recent_like = ActivityLike.objects.create(
            activity=post,
            actor_content_type=identity_ct,
            actor_object_id=str(actors[1].pk),
            created_by=actors[1],
        )

        ActivityLike.objects.filter(pk=old_like.pk).update(
            created_at=old_time
        )

        old_comment = ActivityComment.objects.create(
            activity=post,
            actor_content_type=identity_ct,
            actor_object_id=str(actors[0].pk),
            created_by=actors[0],
            content="Older comment",
        )
        ActivityComment.objects.create(
            activity=post,
            actor_content_type=identity_ct,
            actor_object_id=str(actors[1].pk),
            created_by=actors[1],
            content="Recent comment",
        )
        ActivityComment.objects.filter(pk=old_comment.pk).update(
            created_at=old_time
        )

        old_share = Activity.objects.create(
            publisher_content_type=identity_ct,
            publisher_object_id=str(actors[0].pk),
            created_by=actors[0],
            shared_from=post,
            category="personal",
            activity_type="share",
            content="Older share",
            is_published=True,
        )
        Activity.objects.create(
            publisher_content_type=identity_ct,
            publisher_object_id=str(actors[1].pk),
            created_by=actors[1],
            shared_from=post,
            category="personal",
            activity_type="share",
            content="Recent share",
            is_published=True,
        )
        Activity.objects.filter(pk=old_share.pk).update(
            created_at=old_time
        )

        self.client.force_authenticate(user=self.owner)

        expected = {
            "all": (2, "month"),
            "7d": (1, "day"),
            "30d": (1, "day"),
            "90d": (2, "day"),
            "6m": (2, "month"),
            "1y": (2, "month"),
        }

        for period, (expected_count, granularity) in expected.items():
            with self.subTest(period=period):
                response = self.client.get(
                    self.url, {"period": period}
                )

                self.assertEqual(
                    response.status_code, 200, response.data
                )
                engagement = response.data["dashboards"][0]["engagement"]

                self.assertEqual(engagement["period"], period)
                self.assertEqual(
                    engagement["trend_granularity"], granularity
                )
                self.assertEqual(
                    engagement["totals"],
                    {
                        "likes": expected_count,
                        "comments": expected_count,
                        "shares": expected_count,
                    },
                )
                self.assertEqual(len(engagement["trend"]) > 0, True)

    def test_invalid_engagement_period_returns_400(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.get(self.url, {"period": "invalid"})

        self.assertEqual(response.status_code, 400, response.data)
