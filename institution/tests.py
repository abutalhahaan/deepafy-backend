from datetime import date
from io import BytesIO
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from unittest.mock import patch

from django.apps import apps
from django.urls import reverse
from rest_framework.test import APITestCase

from identity.models import UserIdentity
from institution.models import (
    InstitutionTypeGroup,
    InstitutionType,
    InstitutionProfile,
    InstitutionStaffService,
    UnclaimedPerson,
    InstitutionStaffAttendance,
    InstitutionAttendanceSettings,
    InstitutionHoliday,
    Department,
    Subject,
    InstitutionDepartmentAdmin,
    InstitutionDepartmentSettings,
    InstitutionDepartmentProfile,
)


class InstitutionStaffAttendanceAPITests(APITestCase):
    def setUp(self):
        # Resolve Country through the actual model relation so this test
        # works even if its Django app label differs from its module path.
        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(name="Test Region")
        self.country = country_model.objects.create(
            region=region,
            name="Test Country",
            code="TST",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Test Institution Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Test Institution Type",
        )

        self.owner = UserIdentity.objects.create(
            email="attendance-owner@example.com",
            username="attendance_owner",
        )
        self.other_owner = UserIdentity.objects.create(
            email="attendance-other@example.com",
            username="attendance_other",
        )
        self.staff_identity = UserIdentity.objects.create(
            email="attendance-staff@example.com",
            username="attendance_staff",
        )
        self.other_staff_identity = UserIdentity.objects.create(
            email="attendance-other-staff@example.com",
            username="attendance_other_staff",
        )

        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Test Institution",
            institution_type=institution_type,
            country=self.country,
        )
        self.other_institution = InstitutionProfile.objects.create(
            identity=self.other_owner,
            institution_name="Other Test Institution",
            institution_type=institution_type,
            country=self.country,
        )

        self.staff = InstitutionStaffService.objects.create(
            institution=self.institution,
            identity=self.staff_identity,
            designation="Teacher",
            joining_date=date(2020, 1, 1),
        )
        self.other_staff = InstitutionStaffService.objects.create(
            institution=self.other_institution,
            identity=self.other_staff_identity,
            designation="Teacher",
            joining_date=date(2020, 1, 1),
        )

        self.url = reverse("institution-staff-attendance-save")
        self.attendance_date = "2026-10-05"  # Monday

        self.client.force_authenticate(user=self.owner)

    def payload(self, **overrides):
        data = {
            "staff_service_id": self.staff.id,
            "date": self.attendance_date,
            "status": "P",
        }
        data.update(overrides)
        return data

    def test_unauthenticated_request_is_rejected(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.url,
            self.payload(),
            format="json",
        )

        self.assertIn(response.status_code, (401, 403))
        self.assertEqual(
            InstitutionStaffAttendance.objects.count(),
            0,
        )

    def test_attendance_is_created(self):
        response = self.client.post(
            self.url,
            self.payload(),
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data["created"])
        self.assertEqual(response.data["status"], "P")
        self.assertEqual(
            InstitutionStaffAttendance.objects.filter(
                staff_service=self.staff,
                date=self.attendance_date,
            ).count(),
            1,
        )

    def test_same_date_attendance_is_updated_not_duplicated(self):
        first_response = self.client.post(
            self.url,
            self.payload(status="P"),
            format="json",
        )
        second_response = self.client.post(
            self.url,
            self.payload(status="A"),
            format="json",
        )

        self.assertEqual(first_response.status_code, 201)
        self.assertEqual(second_response.status_code, 200)
        self.assertFalse(second_response.data["created"])

        records = InstitutionStaffAttendance.objects.filter(
            staff_service=self.staff,
            date=self.attendance_date,
        )
        self.assertEqual(records.count(), 1)
        self.assertEqual(records.get().status, "A")

    def test_invalid_attendance_status_is_rejected(self):
        response = self.client.post(
            self.url,
            self.payload(status="X"),
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            InstitutionStaffAttendance.objects.count(),
            0,
        )

    def test_staff_from_another_institution_is_rejected(self):
        response = self.client.post(
            self.url,
            self.payload(staff_service_id=self.other_staff.id),
            format="json",
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            InstitutionStaffAttendance.objects.count(),
            0,
        )

    def test_weekly_holiday_rejects_attendance(self):
        InstitutionAttendanceSettings.objects.create(
            institution=self.institution,
            weekly_holidays=[0],  # Monday
        )

        response = self.client.post(
            self.url,
            self.payload(),
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("weekly holiday", response.data["detail"])
        self.assertEqual(
            InstitutionStaffAttendance.objects.count(),
            0,
        )

    def test_institution_holiday_rejects_attendance(self):
        InstitutionHoliday.objects.create(
            institution=self.institution,
            from_date=date(2026, 10, 5),
            to_date=date(2026, 10, 5),
            name="Test Holiday",
        )

        response = self.client.post(
            self.url,
            self.payload(),
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("institution holiday", response.data["detail"])
        self.assertEqual(
            InstitutionStaffAttendance.objects.count(),
            0,
        )

    def test_manual_staff_attendance_is_created(self):
        person = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Manual Test Staff",
            designation="Assistant Teacher",
            joining_date=date(2020, 1, 1),
        )

        response = self.client.post(
            self.url,
            {
                "unclaimed_person_id": person.id,
                "date": self.attendance_date,
                "status": "P",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data["created"])

        record = InstitutionStaffAttendance.objects.get(
            unclaimed_person=person,
            date=self.attendance_date,
        )
        self.assertEqual(record.status, "P")
        self.assertIsNone(record.staff_service_id)

    def test_manual_staff_same_date_attendance_is_updated_not_duplicated(self):
        person = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Manual Update Staff",
            designation="Assistant Teacher",
            joining_date=date(2020, 1, 1),
        )
        payload = {
            "unclaimed_person_id": person.id,
            "date": self.attendance_date,
            "status": "P",
        }
        first = self.client.post(self.url, payload, format="json")
        payload["status"] = "A"
        second = self.client.post(self.url, payload, format="json")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.data["created"])

        records = InstitutionStaffAttendance.objects.filter(
            unclaimed_person=person, date=self.attendance_date
        )
        self.assertEqual(records.count(), 1)
        self.assertEqual(records.get().status, "A")

    def test_manual_staff_from_another_institution_is_rejected(self):
        person = UnclaimedPerson.objects.create(
            institution=self.other_institution,
            full_name="Other Institution Staff",
            designation="Teacher",
            joining_date=date(2020, 1, 1),
        )
        response = self.client.post(
            self.url,
            {
                "unclaimed_person_id": person.id,
                "date": self.attendance_date,
                "status": "P",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(
            InstitutionStaffAttendance.objects.filter(
                unclaimed_person=person
            ).exists()
        )

    def test_both_staff_identifiers_are_rejected(self):
        person = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Manual Both IDs Staff",
            designation="Teacher",
            joining_date=date(2020, 1, 1),
        )
        response = self.client.post(
            self.url,
            {
                "staff_service_id": self.staff.id,
                "unclaimed_person_id": person.id,
                "date": self.attendance_date,
                "status": "P",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(InstitutionStaffAttendance.objects.count(), 0)

    def test_monthly_api_returns_both_staff_sources_and_saved_statuses(self):
        person = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Monthly Manual Staff",
            designation="Assistant Teacher",
            joining_date=date(2020, 1, 1),
        )
        deepafy = self.client.post(
            self.url,
            {
                "staff_service_id": self.staff.id,
                "date": self.attendance_date,
                "status": "P",
            },
            format="json",
        )
        manual = self.client.post(
            self.url,
            {
                "unclaimed_person_id": person.id,
                "date": self.attendance_date,
                "status": "A",
            },
            format="json",
        )
        self.assertEqual(deepafy.status_code, 201)
        self.assertEqual(manual.status_code, 201)

        response = self.client.get(
            reverse("institution-staff-attendance-monthly"),
            {"year": 2026, "month": 10},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)

        rows = response.data["teachers_staff"]
        deepafy_row = next(row for row in rows if row["staff_source"] == "deepafy")
        manual_row = next(row for row in rows if row["staff_source"] == "manual")
        self.assertEqual(deepafy_row["attendance"]["5"], "P")
        self.assertEqual(manual_row["attendance"]["5"], "A")


    def test_monthly_api_retires_due_staff_from_both_sources_and_preserves_attendance(self):
        from datetime import timedelta
        from django.utils import timezone

        today = timezone.localdate()
        self.staff.retirement_date = today - timedelta(days=1)
        self.staff.save(update_fields=['retirement_date'])

        person = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name='Retirement Test Manual Staff',
            designation='Assistant',
            joining_date=date(2020, 1, 1),
            retirement_date=today,
        )

        existing_attendance = InstitutionStaffAttendance.objects.create(
            staff_service=self.staff,
            date=today,
            status=InstitutionStaffAttendance.STATUS_PRESENT,
        )

        response = self.client.get(
            reverse('institution-staff-attendance-monthly'),
            {'year': today.year, 'month': today.month},
        )

        self.assertEqual(response.status_code, 200)

        self.staff.refresh_from_db()
        person.refresh_from_db()

        self.assertEqual(self.staff.status, InstitutionStaffService.STATUS_RETIRED)
        self.assertEqual(person.status, UnclaimedPerson.STATUS_RETIRED)
        self.assertTrue(
            InstitutionStaffAttendance.objects.filter(
                id=existing_attendance.id,
                staff_service=self.staff,
                date=today,
                status=InstitutionStaffAttendance.STATUS_PRESENT,
            ).exists()
        )

    def test_monthly_api_does_not_retire_future_or_inactive_staff(self):
        from datetime import timedelta
        from django.utils import timezone

        today = timezone.localdate()

        self.staff.retirement_date = today
        self.staff.is_active = False
        self.staff.save(update_fields=['retirement_date', 'is_active'])

        future_person = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name='Future Retirement Staff',
            designation='Assistant',
            joining_date=date(2020, 1, 1),
            retirement_date=today + timedelta(days=1),
        )

        response = self.client.get(
            reverse('institution-staff-attendance-monthly'),
            {'year': today.year, 'month': today.month},
        )

        self.assertEqual(response.status_code, 200)

        self.staff.refresh_from_db()
        future_person.refresh_from_db()

        self.assertEqual(self.staff.status, InstitutionStaffService.STATUS_RUNNING)
        self.assertEqual(future_person.status, UnclaimedPerson.STATUS_RUNNING)


    def test_public_monthly_api_exposes_both_staff_sources_and_attendance(self):
        from django.utils import timezone

        attendance_day = date.fromisoformat(self.attendance_date)
        check_in = timezone.now()

        person = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Public Manual Staff",
            designation="Assistant Teacher",
            joining_date=date(2020, 1, 1),
        )

        InstitutionStaffAttendance.objects.create(
            staff_service=self.staff,
            date=attendance_day,
            status=InstitutionStaffAttendance.STATUS_PRESENT,
            check_in_time=check_in,
        )
        InstitutionStaffAttendance.objects.create(
            unclaimed_person=person,
            date=attendance_day,
            status=InstitutionStaffAttendance.STATUS_PRESENT,
            check_in_time=check_in,
        )
        InstitutionStaffAttendance.objects.create(
            staff_service=self.other_staff,
            date=attendance_day,
            status=InstitutionStaffAttendance.STATUS_PRESENT,
            check_in_time=check_in,
        )

        self.client.force_authenticate(user=None)

        response = self.client.get(
            reverse(
                "institution-staff-attendance-monthly-public",
                kwargs={"username": self.owner.username},
            ),
            {"year": 2026, "month": 10},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)

        rows = response.data["teachers_staff"]
        deepafy_row = next(
            row for row in rows if row["staff_source"] == "deepafy"
        )
        manual_row = next(
            row for row in rows if row["staff_source"] == "manual"
        )

        self.assertEqual(deepafy_row["attendance"]["5"], "P")
        self.assertEqual(manual_row["attendance"]["5"], "P")
        self.assertEqual(
            deepafy_row["check_in_times"]["5"],
            timezone.localtime(check_in).strftime("%I:%M %p"),
        )
        self.assertEqual(
            manual_row["check_in_times"]["5"],
            timezone.localtime(check_in).strftime("%I:%M %p"),
        )
        self.assertEqual(deepafy_row["name"], "attendance_staff")
        self.assertEqual(manual_row["name"], "Public Manual Staff")


    def test_public_monthly_api_excludes_retired_and_inactive_staff(self):
        self.staff.status = InstitutionStaffService.STATUS_RETIRED
        self.staff.save(update_fields=["status"])

        person = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Inactive Public Staff",
            designation="Assistant",
            joining_date=date(2020, 1, 1),
            is_active=False,
        )

        response = self.client.get(
            reverse(
                "institution-staff-attendance-monthly-public",
                kwargs={"username": self.owner.username},
            ),
            {"year": 2026, "month": 10},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 0)
        self.assertEqual(response.data["teachers_staff"], [])


class InstitutionResultsAPITests(APITestCase):
    """API tests for institution class subjects, exams and marks."""

    def setUp(self):
        from datetime import date
        from institution.models import (
            Subject,
            InstitutionAcademicLevel,
            InstitutionAcademicSession,
        )

        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(name="Results Test Region")
        country = country_model.objects.create(
            region=region,
            name="Results Test Country",
            code="RST",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Results Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Results Test Type",
        )

        self.owner = UserIdentity.objects.create(
            email="results-owner@example.com",
            username="results_owner",
        )
        self.other_owner = UserIdentity.objects.create(
            email="results-other@example.com",
            username="results_other",
        )

        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Results Test Institution",
            institution_type=institution_type,
            country=country,
            global_identity_code="RST",
        )
        self.other_institution = InstitutionProfile.objects.create(
            identity=self.other_owner,
            institution_name="Other Results Institution",
            institution_type=institution_type,
            country=country,
            global_identity_code="RST2",
        )

        self.level = InstitutionAcademicLevel.objects.create(
            institution=self.institution,
            level_type="Class",
            name="Class 6",
        )
        self.other_level = InstitutionAcademicLevel.objects.create(
            institution=self.other_institution,
            level_type="Class",
            name="Class 6",
        )
        self.session = InstitutionAcademicSession.objects.create(
            institution=self.institution,
            name="2026",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
            status="ACTIVE",
            is_current=True,
        )
        self.other_session = InstitutionAcademicSession.objects.create(
            institution=self.other_institution,
            name="2026",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
            status="ACTIVE",
            is_current=True,
        )
        self.subject = Subject.objects.create(
            name="Results Test Mathematics",
            code="RTM",
            is_active=True,
        )

        self.client.force_authenticate(user=self.owner)



    def test_department_settings_owner_can_update_all_permissions(self):
        from institution.models import Department

        department = Department.objects.create(
            name="Settings Owner Test Department"
        )
        self.institution.departments.add(department)

        payload = {
            "can_manage_students": True,
            "can_manage_subjects": True,
            "can_manage_attendance": False,
            "can_manage_marks": True,
            "can_manage_results": False,
            "can_publish_results": True,
        }

        response = self.client.put(
            reverse("institution-department-settings", args=[department.id]),
            payload,
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

        for field, expected in payload.items():
            self.assertEqual(response.data[field], expected)

        response = self.client.get(
            reverse("institution-department-settings", args=[department.id])
        )
        self.assertEqual(response.status_code, 200, response.data)
        for field, expected in payload.items():
            self.assertEqual(response.data[field], expected)

    def test_other_institution_owner_cannot_access_department_settings(self):
        from institution.models import Department

        department = Department.objects.create(
            name="Settings Restricted Department"
        )
        self.institution.departments.add(department)

        self.client.force_authenticate(user=self.other_owner)
        response = self.client.put(
            reverse("institution-department-settings", args=[department.id]),
            {"can_manage_marks": True},
            format="json",
        )
        self.assertEqual(response.status_code, 404, response.data)

    def test_department_admin_cannot_update_department_settings(self):
        from institution.models import Department, InstitutionDepartmentAdmin

        department = Department.objects.create(
            name="Settings Admin Restricted Department"
        )
        self.institution.departments.add(department)

        admin = UserIdentity.objects.create(
            email="settings-department-admin@example.com",
            username="settings_department_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )

        self.client.force_authenticate(user=admin)

        response = self.client.get(
            reverse("institution-department-settings", args=[department.id])
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["can_manage_students"])

        response = self.client.put(
            reverse("institution-department-settings", args=[department.id]),
            {"can_manage_marks": True},
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.data)

    def test_department_admin_can_only_list_marks_for_assigned_department(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            Student,
            StudentEnrollment,
        )

        own_department = Department.objects.create(name="Results Own Department")
        other_department = Department.objects.create(name="Results Other Department")
        self.institution.departments.add(own_department, other_department)

        admin = UserIdentity.objects.create(
            email="results-department-admin@example.com",
            username="results_department_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=own_department,
            identity=admin,
            assigned_by=self.owner,
        )

        from institution.models import InstitutionDepartmentSettings

        InstitutionDepartmentSettings.objects.update_or_create(
            institution=self.institution,
            department=own_department,
            defaults={"can_manage_marks": True},
        )

        exam_subject, own_enrollment = self._create_exam_subject_and_enrollment()
        own_enrollment.department = own_department
        own_enrollment.save(update_fields=["department"])

        other_student = Student.objects.create(
            global_student_id="RST-000099",
            name="Other Department Student",
        )
        other_enrollment = StudentEnrollment.objects.create(
            student=other_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            roll="99",
            department=other_department,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.get(
            reverse("institution-exam-marks", args=[exam_subject.id])
        )

        self.assertEqual(response.status_code, 200, response.data)
        returned_ids = {
            row["enrollment_id"] for row in response.data["results"]
        }
        self.assertIn(own_enrollment.id, returned_ids)
        self.assertNotIn(other_enrollment.id, returned_ids)

    def test_department_admin_cannot_save_marks_for_another_department(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            Student,
            StudentEnrollment,
            InstitutionExamMark,
        )

        own_department = Department.objects.create(name="Marks Own Department")
        other_department = Department.objects.create(name="Marks Other Department")
        self.institution.departments.add(own_department, other_department)

        admin = UserIdentity.objects.create(
            email="marks-department-admin@example.com",
            username="marks_department_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=own_department,
            identity=admin,
            assigned_by=self.owner,
        )

        exam_subject, _ = self._create_exam_subject_and_enrollment()
        other_student = Student.objects.create(
            global_student_id="RST-000098",
            name="Forbidden Marks Student",
        )
        other_enrollment = StudentEnrollment.objects.create(
            student=other_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            roll="98",
            department=other_department,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-exam-marks", args=[exam_subject.id]),
            {
                "enrollment_id": other_enrollment.id,
                "marks_obtained": "80",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403, response.data)
        self.assertFalse(
            InstitutionExamMark.objects.filter(
                exam_subject=exam_subject,
                enrollment=other_enrollment,
            ).exists()
        )

    def test_class_subject_assignment_and_listing(self):
        response = self.client.post(
            reverse("institution-class-subjects"),
            {
                "academic_level_id": self.level.id,
                "subject_id": self.subject.id,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)

        listed = self.client.get(
            reverse("institution-class-subjects"),
            {"academic_level_id": self.level.id},
        )
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertTrue(
            any(
                item["subject_id"] == self.subject.id
                for item in listed.data["results"]
            )
        )

    def test_class_subject_listing_without_department_excludes_department_assignments(self):
        from institution.models import Department, InstitutionClassSubject

        global_response = self.client.post(
            reverse("institution-class-subjects"),
            {"academic_level_id": self.level.id, "subject_id": self.subject.id},
            format="json",
        )
        self.assertEqual(global_response.status_code, 201, global_response.data)

        department = Department.objects.create(name="Results Listing Department")
        self.institution.departments.add(department)

        department_subject = Subject.objects.create(
            name="Department Only Subject",
            code="DOS",
            department=department,
            is_active=True,
        )
        InstitutionClassSubject.objects.create(
            institution=self.institution,
            academic_level=self.level,
            department=department,
            academic_period="",
            subject=department_subject,
            full_marks=100,
            pass_mark=33,
            is_active=True,
        )

        listed = self.client.get(
            reverse("institution-class-subjects"),
            {"academic_level_id": self.level.id},
        )
        self.assertEqual(listed.status_code, 200, listed.data)
        returned_ids = {item["subject_id"] for item in listed.data["results"]}
        self.assertIn(self.subject.id, returned_ids)
        self.assertNotIn(department_subject.id, returned_ids)

    def test_class_subject_owner_must_select_department_when_active_departments_exist(self):
        from institution.models import Department

        department = Department.objects.create(name="Results Required Department")
        self.institution.departments.add(department)

        response = self.client.post(
            reverse("institution-class-subjects"),
            {"academic_level_id": self.level.id, "subject_id": self.subject.id},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)

    def test_class_subject_cannot_be_assigned_to_another_institutions_level(self):
        response = self.client.post(
            reverse("institution-class-subjects"),
            {
                "academic_level_id": self.other_level.id,
                "subject_id": self.subject.id,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 404)

    def test_exam_rejects_pass_mark_above_full_marks(self):
        response = self.client.post(
            reverse("institution-exams"),
            {
                "academic_session_id": self.session.id,
                "academic_level_id": self.level.id,
                "name": "Invalid Pass Mark Test",
                "category": "INTERNAL",
                "exam_type": "Class Test",
                "full_marks": "100",
                "pass_mark": "101",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_exam_cannot_use_another_institutions_session(self):
        response = self.client.post(
            reverse("institution-exams"),
            {
                "academic_session_id": self.other_session.id,
                "academic_level_id": self.level.id,
                "name": "Foreign Session Test",
                "category": "INTERNAL",
                "exam_type": "Class Test",
                "full_marks": "100",
                "pass_mark": "33",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_exam_creation_and_subject_assignment(self):
        assigned = self.client.post(
            reverse("institution-class-subjects"),
            {
                "academic_level_id": self.level.id,
                "subject_id": self.subject.id,
            },
            format="json",
        )
        self.assertEqual(assigned.status_code, 201, assigned.data)

        created = self.client.post(
            reverse("institution-exams"),
            {
                "academic_session_id": self.session.id,
                "academic_level_id": self.level.id,
                "name": "First Class Test",
                "category": "INTERNAL",
                "exam_type": "Class Test",
                "full_marks": "100",
                "pass_mark": "33",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)

        exam_id = created.data.get("id")
        self.assertIsNotNone(exam_id)

        subject_response = self.client.post(
            reverse("institution-exam-subjects", args=[exam_id]),
            {
                "subject_id": self.subject.id,
                "full_marks": "100",
                "pass_mark": "33",
            },
            format="json",
        )
        self.assertEqual(
            subject_response.status_code,
            201,
            subject_response.data,
        )

    def test_results_email_rejects_unpublished_exam(self):
        exam_subject, enrollment = self._create_exam_subject_and_enrollment()

        response = self.client.post(
            reverse(
                "institution-exam-results-send-email",
                args=[exam_subject.exam.id],
            ),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Publish", response.data["detail"])

    def test_results_email_requires_smtp_configuration(self):
        from django.test import override_settings

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        exam = exam_subject.exam
        exam.is_published = True
        exam.save(update_fields=["is_published"])

        with override_settings(
            EMAIL_HOST="",
            EMAIL_HOST_USER="",
            EMAIL_HOST_PASSWORD="",
        ):
            response = self.client.post(
                reverse(
                    "institution-exam-results-send-email",
                    args=[exam.id],
                ),
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn("SMTP", response.data["detail"])

    def test_results_email_cannot_access_another_institutions_exam(self):
        from institution.models import InstitutionExam

        other_exam = InstitutionExam.objects.create(
            institution=self.other_institution,
            academic_session=self.other_session,
            academic_level=self.other_level,
            name="Other Institution Exam",
            category="INTERNAL",
            exam_type="Class Test",
            full_marks=100,
            pass_mark=33,
            is_published=True,
        )

        response = self.client.post(
            reverse(
                "institution-exam-results-send-email",
                args=[other_exam.id],
            ),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 404)

    def test_unauthenticated_results_request_is_rejected(self):
        self.client.force_authenticate(user=None)
        response = self.client.get(reverse("institution-exams"))
        self.assertIn(response.status_code, (401, 403))

    def test_department_admin_exam_dropdown_includes_shared_and_own_selected_types(self):
        from institution.models import (
            CentralExamType,
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
            InstitutionExam,
            InstitutionExamTypeSelection,
        )

        department = Department.objects.create(
            name="Shared Exam Dropdown Test Department"
        )
        self.institution.departments.add(department)

        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_exam_types=True,
        )

        admin = UserIdentity.objects.create(
            email="shared-exam-dropdown-admin@example.com",
            username="shared_exam_dropdown_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )

        shared_type = CentralExamType.objects.create(
            name="Shared Annual Examination"
        )
        department_type = CentralExamType.objects.create(
            name="Department Assessment"
        )

        InstitutionExamTypeSelection.objects.create(
            institution=self.institution,
            department=None,
            exam_type=shared_type,
        )
        InstitutionExamTypeSelection.objects.create(
            institution=self.institution,
            department=department,
            exam_type=shared_type,
        )
        InstitutionExamTypeSelection.objects.create(
            institution=self.institution,
            department=department,
            exam_type=department_type,
        )

        url = (
            f"{reverse('institution-exams')}?"
            f"academic_session_id={self.session.id}"
            f"&academic_level_id={self.level.id}"
        )

        self.client.force_authenticate(user=admin)
        admin_response = self.client.get(url)

        self.assertEqual(admin_response.status_code, 200, admin_response.data)
        admin_results = admin_response.data["results"]
        admin_type_ids = [item["exam_type_id"] for item in admin_results]

        self.assertCountEqual(
            admin_type_ids,
            [shared_type.id, department_type.id],
        )

        shared_exam = InstitutionExam.objects.get(
            institution=self.institution,
            central_exam_type=shared_type,
            academic_session=self.session,
            academic_level=self.level,
        )
        self.assertIsNone(shared_exam.department)

        department_exam = InstitutionExam.objects.get(
            institution=self.institution,
            central_exam_type=department_type,
            academic_session=self.session,
            academic_level=self.level,
        )
        self.assertEqual(department_exam.department, department)

        self.assertEqual(
            InstitutionExam.objects.filter(
                institution=self.institution,
                central_exam_type=shared_type,
                academic_session=self.session,
                academic_level=self.level,
            ).count(),
            1,
        )

        self.client.force_authenticate(user=self.owner)
        owner_response = self.client.get(url)

        self.assertEqual(owner_response.status_code, 200, owner_response.data)
        owner_type_ids = [
            item["exam_type_id"] for item in owner_response.data["results"]
        ]
        self.assertEqual(owner_type_ids, [shared_type.id])


    def _create_exam_subject_and_enrollment(self):
        from institution.models import (
            Student,
            StudentEnrollment,
            InstitutionClassSubject,
            InstitutionExam,
            InstitutionExamSubject,
        )

        InstitutionClassSubject.objects.create(
            institution=self.institution,
            academic_level=self.level,
            subject=self.subject,
        )
        exam = InstitutionExam.objects.create(
            institution=self.institution,
            academic_session=self.session,
            academic_level=self.level,
            name="Marks Test Exam",
            category="INTERNAL",
            exam_type="Class Test",
            full_marks=100,
            pass_mark=33,
        )
        exam_subject = InstitutionExamSubject.objects.create(
            exam=exam,
            subject=self.subject,
            full_marks=100,
            pass_mark=33,
        )
        student = Student.objects.create(
            global_student_id="RST-000001",
            name="Results Test Student",
        )
        enrollment = StudentEnrollment.objects.create(
            student=student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            roll="1",
        )
        return exam_subject, enrollment

    def test_student_marks_can_be_saved_and_updated(self):
        from institution.models import InstitutionExamMark

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        url = reverse(
            "institution-exam-marks",
            args=[exam_subject.id],
        )

        first = self.client.post(
            url,
            {
                "enrollment_id": enrollment.id,
                "marks_obtained": "75",
            },
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.data["marks_obtained"], "75")

        second = self.client.post(
            url,
            {
                "enrollment_id": enrollment.id,
                "marks_obtained": "82",
            },
            format="json",
        )
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(second.data["marks_obtained"], "82")
        self.assertEqual(
            InstitutionExamMark.objects.filter(
                exam_subject=exam_subject,
                enrollment=enrollment,
            ).count(),
            1,
        )

    def test_absent_student_can_be_saved_without_marks(self):
        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        response = self.client.post(
            reverse("institution-exam-marks", args=[exam_subject.id]),
            {
                "enrollment_id": enrollment.id,
                "is_absent": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["is_absent"])
        self.assertIsNone(response.data["marks_obtained"])

    def test_marks_list_includes_students_without_saved_marks(self):
        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        response = self.client.get(
            reverse("institution-exam-marks", args=[exam_subject.id])
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(len(response.data["results"]), 1)

        row = response.data["results"][0]
        self.assertEqual(row["enrollment_id"], enrollment.id)
        self.assertIsNone(row["marks_obtained"])
        self.assertFalse(row["is_absent"])

    def test_marks_above_full_marks_are_rejected(self):
        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        response = self.client.post(
            reverse("institution-exam-marks", args=[exam_subject.id]),
            {
                "enrollment_id": enrollment.id,
                "marks_obtained": "101",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_enrollment_from_another_session_is_rejected(self):
        from institution.models import Student, StudentEnrollment

        exam_subject, _ = self._create_exam_subject_and_enrollment()
        student = Student.objects.create(
            global_student_id="RST-000002",
            name="Other Session Student",
        )
        other_enrollment = StudentEnrollment.objects.create(
            student=student,
            institution=self.institution,
            academic_session=self.other_session,
            class_name=self.level.name,
            roll="2",
        )
        response = self.client.post(
            reverse("institution-exam-marks", args=[exam_subject.id]),
            {
                "enrollment_id": other_enrollment.id,
                "marks_obtained": "70",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)


    def test_department_admin_cannot_list_other_department_marks(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            Student,
            StudentEnrollment,
        )

        own_department = Department.objects.create(name="Marks Access Own")
        other_department = Department.objects.create(name="Marks Access Other")
        self.institution.departments.add(own_department, other_department)

        admin = UserIdentity.objects.create(
            email="marks-access-admin@example.com",
            username="marks_access_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=own_department,
            identity=admin,
            assigned_by=self.owner,
        )

        from institution.models import InstitutionDepartmentSettings

        InstitutionDepartmentSettings.objects.update_or_create(
            institution=self.institution,
            department=own_department,
            defaults={"can_manage_marks": True},
        )

        exam_subject, own_enrollment = self._create_exam_subject_and_enrollment()
        own_enrollment.department = own_department
        own_enrollment.save(update_fields=["department"])

        other_student = Student.objects.create(
            global_student_id="RST-000097",
            name="Other Department Marks Student",
        )
        other_enrollment = StudentEnrollment.objects.create(
            student=other_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            roll="97",
            department=other_department,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.get(
            reverse("institution-exam-marks", args=[exam_subject.id])
        )

        self.assertEqual(response.status_code, 200, response.data)
        returned_ids = {
            row["enrollment_id"] for row in response.data["results"]
        }
        self.assertIn(own_enrollment.id, returned_ids)
        self.assertNotIn(other_enrollment.id, returned_ids)

    def test_department_admin_can_list_only_assigned_department_subjects(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionClassSubject,
        )

        own_department = Department.objects.create(name="Subjects Access Own")
        other_department = Department.objects.create(name="Subjects Access Other")
        self.institution.departments.add(own_department, other_department)

        admin = UserIdentity.objects.create(
            email="subjects-access-admin@example.com",
            username="subjects_access_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=own_department,
            identity=admin,
            assigned_by=self.owner,
        )

        from institution.models import InstitutionDepartmentSettings

        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=own_department,
            can_manage_subjects=True,
        )

        own_assignment = InstitutionClassSubject.objects.create(
            institution=self.institution,
            academic_level=self.level,
            department=own_department,
            subject=self.subject,
            is_active=True,
        )
        other_subject = type(self.subject).objects.create(
            name="Other Department Test Subject",
            code="ODTS",
            is_active=True,
        )
        other_assignment = InstitutionClassSubject.objects.create(
            institution=self.institution,
            academic_level=self.level,
            department=other_department,
            subject=other_subject,
            is_active=True,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.get(
            reverse("institution-class-subjects"),
            {"academic_level_id": self.level.id},
        )

        self.assertEqual(response.status_code, 200, response.data)
        returned_ids = {item["id"] for item in response.data["results"]}
        self.assertIn(own_assignment.id, returned_ids)
        self.assertNotIn(other_assignment.id, returned_ids)

    def test_department_admin_cannot_assign_subject_to_another_department(self):
        from institution.models import Department, InstitutionDepartmentAdmin

        own_department = Department.objects.create(name="Subjects Write Own")
        other_department = Department.objects.create(name="Subjects Write Other")
        self.institution.departments.add(own_department, other_department)

        admin = UserIdentity.objects.create(
            email="subjects-write-admin@example.com",
            username="subjects_write_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=own_department,
            identity=admin,
            assigned_by=self.owner,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-class-subjects"),
            {
                "academic_level_id": self.level.id,
                "department_id": other_department.id,
                "subjects": [
                    {
                        "subject_id": self.subject.id,
                        "full_marks": 100,
                        "pass_mark": 33,
                    }
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403, response.data)
    def test_department_subject_assignment_rejects_another_departments_subject(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
            Subject,
        )

        own_department = Department.objects.create(name="Subject Validation Own")
        other_department = Department.objects.create(name="Subject Validation Other")
        self.institution.departments.add(own_department, other_department)

        admin = UserIdentity.objects.create(
            email="subject-validation-admin@example.com",
            username="subject_validation_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=own_department,
            identity=admin,
            assigned_by=self.owner,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=own_department,
            can_manage_subjects=True,
        )
        other_subject = Subject.objects.create(
            name="Other Department Subject",
            code="ODS",
            department=other_department,
            is_active=True,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-class-subjects"),
            {
                "academic_level_id": self.level.id,
                "department_id": own_department.id,
                "subjects": [
                    {
                        "subject_id": other_subject.id,
                        "full_marks": 100,
                        "pass_mark": 33,
                    }
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            response.data["detail"],
            "This subject does not belong to the selected department.",
        )

    def test_department_subject_assignment_rejects_global_catalogue_subject(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
        )

        department = Department.objects.create(name="Global Subject Rejection")
        self.institution.departments.add(department)

        admin = UserIdentity.objects.create(
            email="global-subject-admin@example.com",
            username="global_subject_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_subjects=True,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-class-subjects"),
            {
                "academic_level_id": self.level.id,
                "department_id": department.id,
                "subjects": [
                    {
                        "subject_id": self.subject.id,
                        "full_marks": 100,
                        "pass_mark": 33,
                    }
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            response.data["detail"],
            "This subject does not belong to the selected department.",
        )

    def test_owner_can_create_department_specific_subject(self):
        from institution.models import Department, Subject

        department = Department.objects.create(
            name="Owner Subject Creation Department"
        )
        self.institution.departments.add(department)

        response = self.client.post(
            reverse("institution-subjects"),
            {
                "name": "Owner Created Physics",
                "code": "OCP",
                "department_id": department.id,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        subject = Subject.objects.get(id=response.data["id"])
        self.assertEqual(subject.department_id, department.id)
        self.assertEqual(subject.name, "Owner Created Physics")

    def test_department_admin_can_create_assigned_department_subject(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
            Subject,
        )

        department = Department.objects.create(
            name="Admin Subject Creation Department"
        )
        self.institution.departments.add(department)

        admin = UserIdentity.objects.create(
            email="subject-create-admin@example.com",
            username="subject_create_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_subjects=True,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-subjects"),
            {
                "name": "Admin Created Chemistry",
                "code": "ACC",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        subject = Subject.objects.get(id=response.data["id"])
        self.assertEqual(subject.department_id, department.id)

    def test_department_admin_cannot_create_subject_without_permission(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
        )

        department = Department.objects.create(
            name="No Subject Permission Department"
        )
        self.institution.departments.add(department)

        admin = UserIdentity.objects.create(
            email="subject-no-permission@example.com",
            username="subject_no_permission",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_subjects=False,
        )

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-subjects"),
            {
                "name": "Unauthorized Subject",
                "department_id": department.id,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403, response.data)

    def test_grade_scale_can_be_created_and_listed(self):
        response = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "General Grading", "is_default": True},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["name"], "General Grading")

        listed = self.client.get(reverse("institution-grade-scales"))
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertTrue(
            any(item["name"] == "General Grading" for item in listed.data["results"])
        )

    def test_creating_default_grade_scale_clears_previous_default(self):
        from institution.models import InstitutionGradeScale

        first = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "First Default Scale", "is_default": True},
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)

        second = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Second Default Scale", "is_default": True},
            format="json",
        )
        self.assertEqual(second.status_code, 201, second.data)

        defaults = InstitutionGradeScale.objects.filter(
            institution=self.institution,
            is_default=True,
        )
        self.assertEqual(defaults.count(), 1)
        self.assertEqual(defaults.get().id, second.data["id"])

    def test_duplicate_default_scale_preserves_existing_default(self):
        from institution.models import InstitutionGradeScale

        first = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Existing Default", "is_default": True},
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)

        second = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Another Default", "is_default": True},
            format="json",
        )
        self.assertEqual(second.status_code, 201, second.data)

        duplicate = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Existing Default", "is_default": True},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 409, duplicate.data)

        defaults = InstitutionGradeScale.objects.filter(
            institution=self.institution,
            is_default=True,
        )
        self.assertEqual(defaults.count(), 1)
        self.assertEqual(defaults.get().id, second.data["id"])

    def test_valid_grade_range_can_be_created(self):
        scale_response = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Valid Range Scale"},
            format="json",
        )
        self.assertEqual(scale_response.status_code, 201, scale_response.data)

        response = self.client.post(
            reverse(
                "institution-grade-ranges",
                args=[scale_response.data["id"]],
            ),
            {
                "grade_name": "A",
                "min_percentage": "80",
                "max_percentage": "100",
                "grade_point": "5.00",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)

    def test_decimal_grade_point_is_accepted_on_create_and_update(self):
        from institution.models import InstitutionGradeRange, InstitutionGradeScale

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Decimal GPA Scale",
            maximum_gpa="5.00",
        )

        create_response = self.client.post(
            reverse("institution-grade-ranges", args=[scale.id]),
            {
                "grade_name": "A",
                "min_percentage": "80",
                "max_percentage": "100",
                "grade_point": "4.5",
            },
            format="json",
        )
        self.assertEqual(create_response.status_code, 201)

        grade = InstitutionGradeRange.objects.get(
            grade_scale=scale,
            grade_name="A",
        )
        self.assertEqual(grade.grade_point, 4.5)

        update_response = self.client.patch(
            reverse(
                "institution-grade-range-detail",
                args=[scale.id, grade.id],
            ),
            {"grade_point": "3.75"},
            format="json",
        )
        self.assertEqual(update_response.status_code, 200)

        grade.refresh_from_db()
        self.assertEqual(grade.grade_point, 3.75)

    def test_grade_point_cannot_exceed_maximum_gpa(self):
        from institution.models import InstitutionGradeScale, InstitutionGradeRange

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="GPA Validation Scale",
            maximum_gpa="5.00",
        )

        url = reverse(
            "institution-grade-ranges",
            args=[scale.id],
        )

        invalid_create = self.client.post(
            url,
            {
                "grade_name": "A+",
                "min_percentage": "80",
                "max_percentage": "100",
                "grade_point": "5.01",
            },
            format="json",
        )
        self.assertEqual(invalid_create.status_code, 400)

        valid_create = self.client.post(
            url,
            {
                "grade_name": "A",
                "min_percentage": "80",
                "max_percentage": "100",
                "grade_point": "5.00",
            },
            format="json",
        )
        self.assertEqual(valid_create.status_code, 201, valid_create.data)

        grade = InstitutionGradeRange.objects.get(
            grade_scale=scale,
            grade_name="A",
        )

        invalid_update = self.client.patch(
            reverse(
                "institution-grade-range-detail",
                args=[scale.id, grade.id],
            ),
            {"grade_point": "5.01"},
            format="json",
        )
        self.assertEqual(invalid_update.status_code, 400)

        grade.refresh_from_db()
        self.assertEqual(str(grade.grade_point), "5.00")

    def test_published_exam_allows_new_grade_range(self):
        from institution.models import InstitutionGradeScale, InstitutionExam

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Published Results Scale",
        )
        exam = InstitutionExam.objects.create(
            institution=self.institution,
            academic_session=self.session,
            academic_level=self.level,
            name="Published Grade Protection Exam",
            category="INTERNAL",
            exam_type="Class Test",
            full_marks=100,
            pass_mark=33,
            grade_scale=scale,
            is_published=True,
            has_been_published=True,
            grading_snapshot={
                "grade_scale_id": scale.id,
                "name": scale.name,
                "maximum_gpa": "5.00",
                "is_active": True,
                "ranges": [],
            },
        )

        response = self.client.post(
            reverse("institution-grade-ranges", args=[scale.id]),
            {
                "grade_name": "A",
                "min_percentage": "80",
                "max_percentage": "100",
                "grade_point": "5.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(scale.ranges.count(), 1)
        exam.refresh_from_db()
        self.assertEqual(exam.grading_snapshot["ranges"], [])
        self.assertTrue(exam.is_published)

    def test_overlapping_grade_ranges_are_rejected(self):
        scale_response = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Overlap Test Scale"},
            format="json",
        )
        self.assertEqual(scale_response.status_code, 201, scale_response.data)
        url = reverse(
            "institution-grade-ranges",
            args=[scale_response.data["id"]],
        )

        first = self.client.post(
            url,
            {
                "grade_name": "A",
                "min_percentage": "80",
                "max_percentage": "100",
            },
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)

        second = self.client.post(
            url,
            {
                "grade_name": "B",
                "min_percentage": "70",
                "max_percentage": "85",
            },
            format="json",
        )
        self.assertEqual(second.status_code, 400, second.data)

    def test_invalid_grade_percentage_is_rejected(self):
        scale_response = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Invalid Percentage Scale"},
            format="json",
        )
        self.assertEqual(scale_response.status_code, 201, scale_response.data)

        response = self.client.post(
            reverse(
                "institution-grade-ranges",
                args=[scale_response.data["id"]],
            ),
            {
                "grade_name": "Invalid",
                "min_percentage": "-1",
                "max_percentage": "100",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)

    def test_grade_scale_from_another_institution_is_not_accessible(self):
        from institution.models import InstitutionGradeScale

        other_scale = InstitutionGradeScale.objects.create(
            institution=self.other_institution,
            name="Other Institution Scale",
        )
        response = self.client.get(
            reverse(
                "institution-grade-ranges",
                args=[other_scale.id],
            )
        )
        self.assertEqual(response.status_code, 404, response.data)

    def test_grade_range_can_be_updated(self):
        from institution.models import InstitutionGradeScale, InstitutionGradeRange

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Editable Grade Scale",
        )
        grade = InstitutionGradeRange.objects.create(
            grade_scale=scale,
            grade_name="A",
            min_percentage=80,
            max_percentage=100,
            grade_point=5,
        )

        response = self.client.patch(
            reverse(
                "institution-grade-range-detail",
                args=[scale.id, grade.id],
            ),
            {
                "grade_name": "A+",
                "min_percentage": "85",
                "max_percentage": "100",
                "grade_point": "5.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        grade.refresh_from_db()
        self.assertEqual(grade.grade_name, "A+")
        self.assertEqual(str(grade.min_percentage), "85.00")

    def test_grade_range_can_be_deleted(self):
        from institution.models import InstitutionGradeScale, InstitutionGradeRange

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Deletable Grade Scale",
        )
        grade = InstitutionGradeRange.objects.create(
            grade_scale=scale,
            grade_name="F",
            min_percentage=0,
            max_percentage=39.99,
            grade_point=0,
        )

        response = self.client.delete(
            reverse(
                "institution-grade-range-detail",
                args=[scale.id, grade.id],
            )
        )

        self.assertEqual(response.status_code, 204)
        self.assertFalse(InstitutionGradeRange.objects.filter(id=grade.id).exists())

    def test_grade_range_from_another_institution_cannot_be_modified(self):
        from institution.models import InstitutionGradeScale, InstitutionGradeRange

        scale = InstitutionGradeScale.objects.create(
            institution=self.other_institution,
            name="Foreign Grade Scale",
        )
        grade = InstitutionGradeRange.objects.create(
            grade_scale=scale,
            grade_name="A",
            min_percentage=80,
            max_percentage=100,
            grade_point=5,
        )

        url = reverse(
            "institution-grade-range-detail",
            args=[scale.id, grade.id],
        )
        update_response = self.client.patch(
            url,
            {"grade_name": "Changed"},
            format="json",
        )
        delete_response = self.client.delete(url)

        self.assertEqual(update_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)
        grade.refresh_from_db()
        self.assertEqual(grade.grade_name, "A")

    def test_published_exam_allows_grade_range_update_and_delete(self):
        from institution.models import (
            InstitutionGradeScale,
            InstitutionGradeRange,
            InstitutionExam,
        )

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Editable Grade Scale",
        )
        grade = InstitutionGradeRange.objects.create(
            grade_scale=scale,
            grade_name="A",
            min_percentage=80,
            max_percentage=100,
            grade_point=5,
        )
        exam = InstitutionExam.objects.create(
            institution=self.institution,
            academic_session=self.session,
            academic_level=self.level,
            name="Published Snapshot Test",
            category="INTERNAL",
            exam_type="Class Test",
            full_marks=100,
            pass_mark=33,
            grade_scale=scale,
            is_published=True,
            has_been_published=True,
            grading_snapshot={
                "grade_scale_id": scale.id,
                "name": scale.name,
                "maximum_gpa": "5.00",
                "is_active": True,
                "ranges": [
                    {
                        "id": grade.id,
                        "grade_name": "A",
                        "min_percentage": "80.00",
                        "max_percentage": "100.00",
                        "grade_point": "5.00",
                    }
                ],
            },
        )

        url = reverse(
            "institution-grade-range-detail",
            args=[scale.id, grade.id],
        )
        update_response = self.client.patch(
            url,
            {"grade_name": "Changed"},
            format="json",
        )
        self.assertEqual(update_response.status_code, 200, update_response.data)

        delete_response = self.client.delete(url)
        self.assertEqual(delete_response.status_code, 204, getattr(delete_response, "data", None))

        exam.refresh_from_db()
        self.assertEqual(exam.grading_snapshot["ranges"][0]["grade_name"], "A")
        self.assertFalse(scale.ranges.filter(id=grade.id).exists())

    def test_exam_can_use_own_grade_scale(self):
        from institution.models import InstitutionGradeScale

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Exam Specific Scale",
        )
        response = self.client.post(
            reverse("institution-exams"),
            {
                "academic_session_id": self.session.id,
                "academic_level_id": self.level.id,
                "grade_scale_id": scale.id,
                "name": "Graded Class Test",
                "category": "INTERNAL",
                "exam_type": "Class Test",
                "full_marks": "100",
                "pass_mark": "33",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["grade_scale_id"], scale.id)
        self.assertEqual(response.data["grade_scale"], scale.name)

    def test_exam_rejects_another_institutions_grade_scale(self):
        from institution.models import InstitutionGradeScale

        other_scale = InstitutionGradeScale.objects.create(
            institution=self.other_institution,
            name="Foreign Exam Scale",
        )
        response = self.client.post(
            reverse("institution-exams"),
            {
                "academic_session_id": self.session.id,
                "academic_level_id": self.level.id,
                "grade_scale_id": other_scale.id,
                "name": "Invalid Graded Test",
                "category": "INTERNAL",
                "exam_type": "Class Test",
                "full_marks": "100",
                "pass_mark": "33",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)

    def test_exam_without_grade_scale_remains_supported(self):
        response = self.client.post(
            reverse("institution-exams"),
            {
                "academic_session_id": self.session.id,
                "academic_level_id": self.level.id,
                "name": "Unconfigured Grade Test",
                "category": "INTERNAL",
                "exam_type": "Class Test",
                "full_marks": "100",
                "pass_mark": "33",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(response.data["grade_scale_id"])
        self.assertIsNone(response.data["grade_scale"])

    def test_exam_results_are_incomplete_when_marks_are_missing(self):
        exam_subject, enrollment = self._create_exam_subject_and_enrollment()

        response = self.client.get(
            reverse(
                "institution-exam-results",
                args=[exam_subject.exam_id],
            )
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["statistics"]["total_students"], 1)
        self.assertEqual(response.data["statistics"]["incomplete"], 1)
        self.assertEqual(response.data["results"][0]["status"], "INCOMPLETE")
        self.assertIsNone(response.data["results"][0]["percentage"])

    def test_exam_results_calculate_subject_and_overall_statistics(self):
        from institution.models import InstitutionExamMark

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        InstitutionExamMark.objects.create(
            exam_subject=exam_subject,
            enrollment=enrollment,
            marks_obtained=80,
        )

        response = self.client.get(
            reverse(
                "institution-exam-results",
                args=[exam_subject.exam_id],
            )
        )

        self.assertEqual(response.status_code, 200, response.data)
        result = response.data["results"][0]
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["total_obtained"], "80.00")
        self.assertEqual(result["percentage"], "80.00")
        self.assertEqual(result["subjects"][0]["status"], "PASS")
        self.assertEqual(response.data["statistics"]["completed"], 1)
        self.assertEqual(response.data["statistics"]["passed"], 1)
        self.assertEqual(response.data["statistics"]["failed"], 0)
        self.assertEqual(response.data["statistics"]["pass_rate"], "100.00")

    def test_exam_results_assign_merit_roll_by_fail_count_and_marks(self):
        from institution.models import (
            Subject,
            InstitutionExamMark,
            InstitutionExamSubject,
            Student,
            StudentEnrollment,
            InstitutionClassSubject,
        )

        exam_subject, first_enrollment = self._create_exam_subject_and_enrollment()
        exam = exam_subject.exam

        second_subject = Subject.objects.create(
            name="Results Test English",
            code="RTE",
            is_active=True,
        )
        InstitutionClassSubject.objects.create(
            institution=self.institution,
            academic_level=self.level,
            subject=second_subject,
        )
        second_exam_subject = InstitutionExamSubject.objects.create(
            exam=exam,
            subject=second_subject,
            full_marks=100,
            pass_mark=33,
        )

        second_student = Student.objects.create(
            global_student_id="RST-000002",
            name="Second Results Student",
        )
        second_enrollment = StudentEnrollment.objects.create(
            student=second_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            roll="2",
        )

        third_student = Student.objects.create(
            global_student_id="RST-000003",
            name="Third Results Student",
        )
        third_enrollment = StudentEnrollment.objects.create(
            student=third_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            roll="3",
        )

        marks = [
            # One failed subject, total 150.
            (exam_subject, first_enrollment, 20),
            (second_exam_subject, first_enrollment, 130),
            # No failed subjects, total 120: should rank first.
            (exam_subject, second_enrollment, 60),
            (second_exam_subject, second_enrollment, 60),
            # No failed subjects, total 120; higher top subject mark wins.
            (exam_subject, third_enrollment, 80),
            (second_exam_subject, third_enrollment, 40),
        ]
        for subject, enrollment, obtained in marks:
            InstitutionExamMark.objects.create(
                exam_subject=subject,
                enrollment=enrollment,
                marks_obtained=obtained,
            )

        response = self.client.get(
            reverse("institution-exam-results", args=[exam.id])
        )

        self.assertEqual(response.status_code, 200, response.data)
        results = response.data["results"]
        self.assertEqual(
            [item["enrollment_id"] for item in results],
            [third_enrollment.id, second_enrollment.id, first_enrollment.id],
        )
        self.assertEqual([item["merit_roll"] for item in results], [1, 2, 3])
        self.assertEqual(first_enrollment.roll, "1")
        self.assertEqual(second_enrollment.roll, "2")
        self.assertEqual(third_enrollment.roll, "3")

    def test_exam_results_reject_another_institutions_exam(self):
        from institution.models import InstitutionExam

        other_exam = InstitutionExam.objects.create(
            institution=self.other_institution,
            academic_session=self.other_session,
            academic_level=self.other_level,
            name="Private Other Exam",
            category="INTERNAL",
            exam_type="Class Test",
            full_marks=100,
            pass_mark=33,
        )

        response = self.client.get(
            reverse("institution-exam-results", args=[other_exam.id])
        )

        self.assertEqual(response.status_code, 404, response.data)

    def test_exam_publish_rejects_grade_scale_with_percentage_gap(self):
        from institution.models import (
            InstitutionGradeScale,
            InstitutionGradeRange,
        )

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        exam = exam_subject.exam

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Incomplete Coverage Scale",
        )
        exam.grade_scale = scale
        exam.save(update_fields=["grade_scale"])

        InstitutionGradeRange.objects.create(
            grade_scale=scale,
            grade_name="A",
            min_percentage="80.00",
            max_percentage="100.00",
            grade_point="5.00",
        )

        response = self.client.post(
            reverse("institution-exam-publish", args=[exam.id]),
            {"is_published": True},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("cover 0.00 to 100.00", response.data["detail"])

        exam.refresh_from_db()
        self.assertFalse(exam.is_published)

    def test_exam_publish_rejects_incomplete_marks(self):
        from institution.models import InstitutionGradeScale, InstitutionGradeRange

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Complete Scale For Missing Marks",
        )
        InstitutionGradeRange.objects.create(
            grade_scale=scale, grade_name="F",
            min_percentage="0.00", max_percentage="39.99", grade_point="0",
        )
        InstitutionGradeRange.objects.create(
            grade_scale=scale, grade_name="A",
            min_percentage="40.00", max_percentage="100.00", grade_point="5",
        )
        exam_subject.exam.grade_scale = scale
        exam_subject.exam.save(update_fields=["grade_scale"])

        response = self.client.post(
            reverse("institution-exam-publish", args=[exam_subject.exam_id]),
            {"is_published": True},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            response.data["detail"],
            "Cannot publish: some student marks are incomplete.",
        )

    def test_exam_publish_succeeds_when_all_marks_are_complete(self):
        from institution.models import (
            InstitutionExamMark,
            InstitutionExam,
            InstitutionGradeScale,
            InstitutionGradeRange,
        )

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Complete Scale For Successful Publish",
        )
        InstitutionGradeRange.objects.create(
            grade_scale=scale, grade_name="F",
            min_percentage="0.00", max_percentage="39.99", grade_point="0",
        )
        InstitutionGradeRange.objects.create(
            grade_scale=scale, grade_name="A",
            min_percentage="40.00", max_percentage="100.00", grade_point="5",
        )
        exam_subject.exam.grade_scale = scale
        exam_subject.exam.save(update_fields=["grade_scale"])

        InstitutionExamMark.objects.create(
            exam_subject=exam_subject,
            enrollment=enrollment,
            marks_obtained=80,
        )

        response = self.client.post(
            reverse("institution-exam-publish", args=[exam_subject.exam_id]),
            {"is_published": True},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["is_published"])

        exam = InstitutionExam.objects.get(id=exam_subject.exam_id)
        self.assertTrue(exam.is_published)


    def _create_publish_department_admin(self, can_publish=True):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
        )

        department = Department.objects.create(
            name="Publish Test Department"
        )
        self.institution.departments.add(department)

        admin = UserIdentity.objects.create(
            email="publish-department-admin@example.com",
            username="publish_department_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_publish_results=can_publish,
        )
        return admin, department

    def test_department_admin_can_publish_and_unpublish_own_department_exam(self):
        from institution.models import (
            InstitutionExam,
            InstitutionExamMark,
            InstitutionGradeScale,
            InstitutionGradeRange,
        )

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        admin, department = self._create_publish_department_admin(
            can_publish=True
        )
        enrollment.department = department
        enrollment.save(update_fields=["department"])

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Department Publish Test Scale",
        )
        InstitutionGradeRange.objects.create(
            grade_scale=scale,
            grade_name="F",
            min_percentage="0.00",
            max_percentage="39.99",
            grade_point="0",
        )
        InstitutionGradeRange.objects.create(
            grade_scale=scale,
            grade_name="A",
            min_percentage="40.00",
            max_percentage="100.00",
            grade_point="5",
        )
        exam = exam_subject.exam
        exam.grade_scale = scale
        exam.save(update_fields=["grade_scale"])

        InstitutionExamMark.objects.create(
            exam_subject=exam_subject,
            enrollment=enrollment,
            marks_obtained=80,
        )

        self.client.force_authenticate(user=admin)

        publish_response = self.client.post(
            reverse("institution-exam-publish", args=[exam.id]),
            {"is_published": True},
            format="json",
        )
        self.assertEqual(
            publish_response.status_code, 200, publish_response.data
        )
        self.assertTrue(publish_response.data["is_published"])

        unpublish_response = self.client.post(
            reverse("institution-exam-publish", args=[exam.id]),
            {"is_published": False},
            format="json",
        )
        self.assertEqual(
            unpublish_response.status_code, 200, unpublish_response.data
        )
        self.assertFalse(unpublish_response.data["is_published"])

        exam.refresh_from_db()
        self.assertFalse(exam.is_published)

    def test_department_admin_cannot_publish_without_permission(self):
        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        admin, department = self._create_publish_department_admin(
            can_publish=False
        )
        enrollment.department = department
        enrollment.save(update_fields=["department"])

        self.client.force_authenticate(user=admin)
        for publish_value in (True, False):
            with self.subTest(is_published=publish_value):
                response = self.client.post(
                    reverse(
                        "institution-exam-publish",
                        args=[exam_subject.exam_id],
                    ),
                    {"is_published": publish_value},
                    format="json",
                )
                self.assertEqual(
                    response.status_code, 403, response.data
                )

    def test_department_admin_cannot_publish_exam_with_multiple_departments(self):
        from institution.models import (
            Department,
            Student,
            StudentEnrollment,
        )

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        admin, assigned_department = self._create_publish_department_admin(
            can_publish=True
        )
        other_department = Department.objects.create(
            name="Other Publish Test Department"
        )
        self.institution.departments.add(other_department)

        enrollment.department = assigned_department
        enrollment.save(update_fields=["department"])

        other_student = Student.objects.create(
            global_student_id="RST-000002",
            name="Other Department Student",
        )
        StudentEnrollment.objects.create(
            student=other_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            roll="2",
            department=other_department,
        )

        self.client.force_authenticate(user=admin)
        for publish_value in (True, False):
            with self.subTest(is_published=publish_value):
                response = self.client.post(
                    reverse(
                        "institution-exam-publish",
                        args=[exam_subject.exam_id],
                    ),
                    {"is_published": publish_value},
                    format="json",
                )
                self.assertEqual(
                    response.status_code, 403, response.data
                )

    def test_grading_snapshot_survives_scale_edit_unpublish_and_republish(self):
        from institution.models import (
            InstitutionExam,
            InstitutionExamMark,
            InstitutionGradeScale,
            InstitutionGradeRange,
        )

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Original Snapshot Scale",
        )
        InstitutionGradeRange.objects.create(
            grade_scale=scale,
            grade_name="F",
            min_percentage="0.00",
            max_percentage="39.99",
            grade_point="0.00",
        )
        InstitutionGradeRange.objects.create(
            grade_scale=scale,
            grade_name="A",
            min_percentage="40.00",
            max_percentage="100.00",
            grade_point="5.00",
        )
        exam_subject.exam.grade_scale = scale
        exam_subject.exam.save(update_fields=["grade_scale"])
        InstitutionExamMark.objects.create(
            exam_subject=exam_subject,
            enrollment=enrollment,
            marks_obtained=80,
        )

        publish_url = reverse(
            "institution-exam-publish",
            args=[exam_subject.exam_id],
        )
        first_publish = self.client.post(
            publish_url,
            {"is_published": True},
            format="json",
        )
        self.assertEqual(first_publish.status_code, 200, first_publish.data)

        exam = InstitutionExam.objects.get(id=exam_subject.exam_id)
        original_snapshot = exam.grading_snapshot
        self.assertIsNotNone(original_snapshot)
        self.assertEqual(original_snapshot["name"], "Original Snapshot Scale")
        self.assertEqual(
            [item["grade_name"] for item in original_snapshot["ranges"]],
            ["F", "A"],
        )

        unpublish = self.client.post(
            publish_url,
            {"is_published": False},
            format="json",
        )
        self.assertEqual(unpublish.status_code, 200, unpublish.data)

        scale.name = "Edited Scale Name"
        scale.save(update_fields=["name"])
        grade_a = scale.ranges.get(grade_name="A")
        grade_a.grade_name = "A+"
        grade_a.grade_point = "4.00"
        grade_a.save(update_fields=["grade_name", "grade_point"])

        republish = self.client.post(
            publish_url,
            {"is_published": True},
            format="json",
        )
        self.assertEqual(republish.status_code, 200, republish.data)

        exam.refresh_from_db()
        self.assertEqual(exam.grading_snapshot, original_snapshot)

        results = self.client.get(
            reverse("institution-exam-results", args=[exam.id])
        )
        self.assertEqual(results.status_code, 200, results.data)
        self.assertEqual(results.data["grade_scale"], "Original Snapshot Scale")
        self.assertEqual(results.data["results"][0]["subjects"][0]["grade"], "A")
        self.assertEqual(
            results.data["results"][0]["subjects"][0]["grade_point"],
            "5.00",
        )


    def test_exam_publish_rejects_another_institutions_exam(self):
        from institution.models import InstitutionExam

        other_exam = InstitutionExam.objects.create(
            institution=self.other_institution,
            academic_session=self.other_session,
            academic_level=self.other_level,
            name="Private Publish Test",
            category="INTERNAL",
            exam_type="Class Test",
            full_marks=100,
            pass_mark=33,
        )

        response = self.client.post(
            reverse("institution-exam-publish", args=[other_exam.id]),
            {"is_published": True},
            format="json",
        )

        self.assertEqual(response.status_code, 404, response.data)

    def test_published_exam_rejects_marks_changes(self):
        from institution.models import InstitutionExamMark

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        InstitutionExamMark.objects.create(
            exam_subject=exam_subject,
            enrollment=enrollment,
            marks_obtained=75,
        )
        exam_subject.exam.is_published = True
        exam_subject.exam.save(update_fields=["is_published"])

        response = self.client.post(
            reverse("institution-exam-marks", args=[exam_subject.id]),
            {
                "enrollment_id": enrollment.id,
                "marks_obtained": "82",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("Unpublish the exam first.", response.data["detail"])
        saved_mark = InstitutionExamMark.objects.get(
            exam_subject=exam_subject,
            enrollment=enrollment,
        )
        self.assertEqual(str(saved_mark.marks_obtained), "75.00")

    def test_published_exam_rejects_subject_changes(self):
        from institution.models import InstitutionExamSubject

        exam_subject, _ = self._create_exam_subject_and_enrollment()
        exam = exam_subject.exam
        exam.is_published = True
        exam.save(update_fields=["is_published"])

        response = self.client.post(
            reverse("institution-exam-subjects", args=[exam.id]),
            {
                "subject_id": self.subject.id,
                "full_marks": "100",
                "pass_mark": "33",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("already been published", response.data["detail"])
        self.assertEqual(
            InstitutionExamSubject.objects.filter(exam=exam).count(),
            1,
        )

    def test_unpublished_exam_still_rejects_subject_changes_after_first_publish(self):
        from institution.models import InstitutionExam, InstitutionExamSubject

        exam_subject, _ = self._create_exam_subject_and_enrollment()
        exam = exam_subject.exam

        exam.is_published = True
        exam.has_been_published = True
        exam.save(update_fields=["is_published", "has_been_published"])

        response = self.client.post(
            reverse("institution-exam-publish", args=[exam.id]),
            {"is_published": False},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

        response = self.client.post(
            reverse("institution-exam-subjects", args=[exam.id]),
            {
                "subject_id": self.subject.id,
                "full_marks": "100",
                "pass_mark": "33",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("already been published", response.data["detail"])
        self.assertEqual(InstitutionExamSubject.objects.filter(exam=exam).count(), 1)

    def test_unpublished_exam_allows_marks_changes_after_first_publish(self):
        from institution.models import InstitutionExamMark

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        InstitutionExamMark.objects.create(
            exam_subject=exam_subject,
            enrollment=enrollment,
            marks_obtained=75,
        )
        exam = exam_subject.exam
        exam.is_published = True
        exam.has_been_published = True
        exam.save(update_fields=["is_published", "has_been_published"])

        response = self.client.post(
            reverse("institution-exam-publish", args=[exam.id]),
            {"is_published": False},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

        response = self.client.post(
            reverse("institution-exam-marks", args=[exam_subject.id]),
            {
                "enrollment_id": enrollment.id,
                "marks_obtained": "82",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["marks_obtained"], "82")

    def test_unpublished_exam_allows_marks_changes(self):
        from institution.models import InstitutionExamMark

        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        InstitutionExamMark.objects.create(
            exam_subject=exam_subject,
            enrollment=enrollment,
            marks_obtained=75,
        )

        response = self.client.post(
            reverse("institution-exam-marks", args=[exam_subject.id]),
            {
                "enrollment_id": enrollment.id,
                "marks_obtained": "82",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["marks_obtained"], "82")


    def _create_versioned_grade_scale(self):
        from institution.models import (
            InstitutionGradeScale,
            InstitutionGradeRange,
            InstitutionGradeScaleVersion,
        )

        scale = InstitutionGradeScale.objects.create(
            institution=self.institution,
            name="Version Test Scale",
            maximum_gpa="5.00",
            is_default=True,
            is_active=True,
        )
        ranges = [
            ("A", "80.00", "100.00", "5.00"),
            ("B", "60.00", "79.99", "4.00"),
            ("F", "0.00", "59.99", "0.00"),
        ]
        for grade_name, minimum, maximum, point in ranges:
            InstitutionGradeRange.objects.create(
                grade_scale=scale,
                grade_name=grade_name,
                min_percentage=minimum,
                max_percentage=maximum,
                grade_point=point,
            )

        version = InstitutionGradeScaleVersion.objects.create(
            grade_scale=scale,
            version_number=1,
            name=scale.name,
            maximum_gpa=scale.maximum_gpa,
            ranges_snapshot=[
                {
                    "grade_name": grade_name,
                    "min_percentage": minimum,
                    "max_percentage": maximum,
                    "grade_point": point,
                }
                for grade_name, minimum, maximum, point in ranges
            ],
            is_active=True,
        )
        scale.active_version = version
        scale.save(update_fields=["active_version"])
        return scale, version

    def test_grade_scale_version_does_not_increment_without_changes(self):
        from institution.models import InstitutionGradeScaleVersion

        scale, version = self._create_versioned_grade_scale()
        url = reverse(
            "institution-grade-scale-versions",
            args=[scale.id],
        )
        payload = {
            "name": scale.name,
            "maximum_gpa": "5.00",
            "ranges": version.ranges_snapshot,
        }

        response = self.client.post(url, payload, format="json")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["created"])
        self.assertEqual(
            InstitutionGradeScaleVersion.objects.filter(
                grade_scale=scale
            ).count(),
            1,
        )

    def test_grade_scale_version_increments_when_configuration_changes(self):
        from institution.models import InstitutionGradeScaleVersion

        scale, version = self._create_versioned_grade_scale()
        url = reverse(
            "institution-grade-scale-versions",
            args=[scale.id],
        )
        payload = {
            "name": scale.name,
            "maximum_gpa": "5.00",
            "ranges": [
                {
                    **item,
                    "grade_point": (
                        "4.50" if item["grade_name"] == "B"
                        else item["grade_point"]
                    ),
                }
                for item in version.ranges_snapshot
            ],
        }

        response = self.client.post(url, payload, format="json")

        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["created"])
        self.assertEqual(response.data["version"]["version_number"], 2)
        self.assertEqual(
            InstitutionGradeScaleVersion.objects.filter(
                grade_scale=scale
            ).count(),
            2,
        )

    def test_grade_scale_previous_version_can_be_activated(self):
        from institution.models import (
            InstitutionGradeScaleVersion,
            InstitutionGradeRange,
        )

        scale, version1 = self._create_versioned_grade_scale()
        save_url = reverse(
            "institution-grade-scale-versions",
            args=[scale.id],
        )
        changed_ranges = [
            {
                **item,
                "grade_point": (
                    "4.50" if item["grade_name"] == "B"
                    else item["grade_point"]
                ),
            }
            for item in version1.ranges_snapshot
        ]
        response = self.client.post(
            save_url,
            {
                "name": scale.name,
                "maximum_gpa": "5.00",
                "ranges": changed_ranges,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        version2_id = response.data["version"]["id"]

        activate_url = reverse(
            "institution-grade-scale-activate-version",
            args=[scale.id, version1.id],
        )
        response = self.client.post(activate_url, format="json")

        self.assertEqual(response.status_code, 200, response.data)
        scale.refresh_from_db()
        self.assertEqual(scale.active_version_id, version1.id)
        self.assertEqual(
            InstitutionGradeScaleVersion.objects.get(id=version1.id).is_active,
            True,
        )
        self.assertFalse(
            InstitutionGradeScaleVersion.objects.get(id=version2_id).is_active
        )
        restored = list(
            InstitutionGradeRange.objects.filter(grade_scale=scale)
            .order_by("grade_name")
            .values_list("grade_name", "grade_point")
        )
        self.assertEqual(
            [(name, str(point)) for name, point in restored],
            [("A", "5.00"), ("B", "4.00"), ("F", "0.00")],
        )


    def _create_department_admin_for_access_test(
        self, *, can_manage_students=False, can_manage_attendance=False
    ):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
        )

        department = Department.objects.create(
            name="Access Test Department"
        )
        self.institution.departments.add(department)

        admin = UserIdentity.objects.create(
            email="access-department-admin@example.com",
            username="access_department_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_students=can_manage_students,
            can_manage_attendance=can_manage_attendance,
        )
        return admin, department

    def test_owner_can_create_student_without_department(self):
        from institution.models import Student, StudentInstitutionIdentity

        response = self.client.post(
            reverse("institution-student-create"),
            {"name": "Departmentless Student"},
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        student_data = response.data["student"]
        self.assertTrue(student_data["global_student_id"].startswith("RST-"))
        self.assertTrue(
            Student.objects.filter(
                global_student_id=student_data["global_student_id"],
                name="Departmentless Student",
            ).exists()
        )
        self.assertTrue(
            StudentInstitutionIdentity.objects.filter(
                institution=self.institution,
                global_student_id=student_data["global_student_id"],
            ).exists()
        )

    def test_owner_can_enroll_student_without_department(self):
        from institution.models import (
            Student,
            StudentEnrollment,
            StudentInstitutionIdentity,
            StudentEnrollmentAcademicValue,
        )

        student = Student.objects.create(
            global_student_id="RST-DEPTLESS-001",
            name="Departmentless Enrollment Student",
        )
        StudentInstitutionIdentity.objects.create(
            student=student,
            institution=self.institution,
            global_student_id=student.global_student_id,
        )

        response = self.client.post(
            reverse("institution-student-enrollment"),
            {
                "global_student_id": student.global_student_id,
                "academic_session_id": self.session.id,
                "class_name": self.level.name,
                "academic_values": [
                    {
                        "academic_level_id": self.level.id,
                        "value": self.level.name,
                    }
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(response.data["enrollment"]["department"])
        self.assertEqual(
            response.data["enrollment"]["class_name"],
            self.level.name,
        )
        self.assertTrue(
            StudentEnrollment.objects.filter(
                student=student,
                institution=self.institution,
                academic_session=self.session,
                department__isnull=True,
                class_name=self.level.name,
            ).exists()
        )
        self.assertTrue(
            StudentEnrollmentAcademicValue.objects.filter(
                enrollment__student=student,
                academic_level=self.level,
                value=self.level.name,
            ).exists()
        )

    def test_department_admin_student_endpoints_require_permission(self):
        admin, _department = self._create_department_admin_for_access_test()
        self.client.force_authenticate(user=admin)

        create_response = self.client.get(
            reverse("institution-student-create")
        )
        self.assertEqual(create_response.status_code, 403, create_response.data)

        enrollment_response = self.client.get(
            reverse("institution-student-enrollment"),
            {"global_student_id": "UNKNOWN-STUDENT"},
        )
        self.assertEqual(
            enrollment_response.status_code, 403, enrollment_response.data
        )

    def test_department_admin_can_list_students_only_in_assigned_department(self):
        from institution.models import (
            Student,
            StudentEnrollment,
            StudentInstitutionIdentity,
        )

        admin, own_department = self._create_department_admin_for_access_test(
            can_manage_students=True
        )
        other_department = self._create_extra_department_for_access_test()

        own_student = Student.objects.create(
            global_student_id="RST-OWN-001",
            name="Own Department Student",
        )
        StudentInstitutionIdentity.objects.create(
            student=own_student,
            institution=self.institution,
            global_student_id=own_student.global_student_id,
        )
        StudentEnrollment.objects.create(
            student=own_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            department=own_department,
            roll="1",
        )

        other_student = Student.objects.create(
            global_student_id="RST-OTHER-001",
            name="Other Department Student",
        )
        StudentInstitutionIdentity.objects.create(
            student=other_student,
            institution=self.institution,
            global_student_id=other_student.global_student_id,
        )
        StudentEnrollment.objects.create(
            student=other_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            department=other_department,
            roll="2",
        )

        self.client.force_authenticate(user=admin)
        response = self.client.get(reverse("institution-student-create"))

        self.assertEqual(response.status_code, 200, response.data)
        returned_ids = {
            student["global_student_id"]
            for student in response.data["students"]
        }
        self.assertIn(own_student.global_student_id, returned_ids)
        self.assertNotIn(other_student.global_student_id, returned_ids)

    def test_department_admin_cannot_access_other_department_student_enrollment(self):
        from institution.models import (
            Student,
            StudentEnrollment,
            StudentInstitutionIdentity,
        )

        admin, _own_department = self._create_department_admin_for_access_test(
            can_manage_students=True
        )
        other_department = self._create_extra_department_for_access_test()

        student = Student.objects.create(
            global_student_id="RST-OTHER-002",
            name="Restricted Department Student",
        )
        StudentInstitutionIdentity.objects.create(
            student=student,
            institution=self.institution,
            global_student_id=student.global_student_id,
        )
        StudentEnrollment.objects.create(
            student=student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            department=other_department,
            roll="3",
        )

        self.client.force_authenticate(user=admin)
        response = self.client.get(
            reverse("institution-student-enrollment"),
            {"global_student_id": student.global_student_id},
        )

        self.assertEqual(response.status_code, 403, response.data)

    def test_monthly_attendance_running_only_preserves_historical_enrollments(self):
        from datetime import date, timedelta
        from institution.models import (
            Student,
            StudentEnrollment,
        )

        _exam_subject, running_enrollment = (
            self._create_exam_subject_and_enrollment()
        )

        expected_ids = {
            running_enrollment.student.global_student_id:
                StudentEnrollment.STATUS_RUNNING,
        }

        for index, enrollment_status in enumerate([
            StudentEnrollment.STATUS_GRADUATED,
            StudentEnrollment.STATUS_TRANSFERRED,
            StudentEnrollment.STATUS_DROPPED,
        ], start=2):
            student = Student.objects.create(
                global_student_id=f"RST-00000{index}",
                name=f"Historical Test Student {index}",
            )
            enrollment = StudentEnrollment.objects.create(
                student=student,
                institution=self.institution,
                academic_session=self.session,
                class_name=self.level.name,
                roll=str(index),
                status=enrollment_status,
            )
            expected_ids[student.global_student_id] = enrollment_status

        today = date.today()
        self.client.force_authenticate(user=self.owner)

        current_response = self.client.get(
            reverse("institution-attendance-monthly"),
            {
                "year": today.year,
                "month": today.month,
                "running_only": "1",
            },
        )
        self.assertEqual(
            current_response.status_code, 200, current_response.data
        )
        current_ids = {
            student["global_student_id"]
            for student in current_response.data["students"]
        }
        self.assertEqual(
            current_ids,
            {
                student_id
                for student_id, enrollment_status in expected_ids.items()
                if enrollment_status == StudentEnrollment.STATUS_RUNNING
            },
        )

        previous_month = today.replace(day=1) - timedelta(days=1)
        historical_response = self.client.get(
            reverse("institution-attendance-monthly"),
            {
                "year": previous_month.year,
                "month": previous_month.month,
                "running_only": "1",
            },
        )
        self.assertEqual(
            historical_response.status_code, 200, historical_response.data
        )
        historical_ids = {
            student["global_student_id"]
            for student in historical_response.data["students"]
        }
        self.assertEqual(historical_ids, set(expected_ids))

        default_response = self.client.get(
            reverse("institution-attendance-monthly"),
            {
                "year": previous_month.year,
                "month": previous_month.month,
            },
        )
        self.assertEqual(
            default_response.status_code, 200, default_response.data
        )
        default_ids = {
            student["global_student_id"]
            for student in default_response.data["students"]
        }
        self.assertEqual(default_ids, set(expected_ids))

    def test_department_admin_attendance_endpoints_require_permission(self):
        admin, _department = self._create_department_admin_for_access_test()
        self.client.force_authenticate(user=admin)

        monthly_response = self.client.get(
            reverse("institution-attendance-monthly"),
            {"year": 2026, "month": 10},
        )
        self.assertEqual(
            monthly_response.status_code, 200, monthly_response.data
        )
        self.assertFalse(
            monthly_response.data["can_manage_attendance"]
        )

        save_response = self.client.post(
            reverse("institution-student-attendance-save"),
            {"date": "2026-10-25", "enrollment_id": 999999, "status": "P"},
            format="json",
        )
        self.assertEqual(save_response.status_code, 403, save_response.data)

    def test_department_admin_cannot_change_attendance_for_other_department(self):
        from datetime import date
        from institution.models import StudentEnrollment

        admin, assigned_department = self._create_department_admin_for_access_test(
            can_manage_attendance=True
        )
        _exam_subject, enrollment = self._create_exam_subject_and_enrollment()

        other_department = self._create_extra_department_for_access_test()
        enrollment.department = other_department
        enrollment.save(update_fields=["department"])

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-student-attendance-save"),
            {
                "date": date.today().isoformat(),
                "enrollment_id": enrollment.id,
                "status": "P",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 404, response.data)

    def test_department_admin_can_save_attendance_in_assigned_department(self):
        from datetime import date
        from institution.models import StudentAttendance

        admin, department = self._create_department_admin_for_access_test(
            can_manage_attendance=True
        )
        _exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        enrollment.department = department
        enrollment.save(update_fields=["department"])

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-student-attendance-save"),
            {
                "date": date.today().isoformat(),
                "enrollment_id": enrollment.id,
                "status": "P",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(
            StudentAttendance.objects.filter(
                enrollment=enrollment,
                date=date.today(),
                status="P",
            ).exists()
        )

    def test_owner_can_bulk_save_student_attendance(self):
        from datetime import date
        from institution.models import (
            Student,
            StudentEnrollment,
            StudentAttendance,
        )

        _exam_subject, first_enrollment = self._create_exam_subject_and_enrollment()

        second_student = Student.objects.create(
            global_student_id="RST-BULK-0002",
            name="Bulk Attendance Student Two",
        )
        second_enrollment = StudentEnrollment.objects.create(
            student=second_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            roll="2",
        )

        StudentAttendance.objects.create(
            enrollment=first_enrollment,
            date=date.today(),
            status="A",
        )

        self.client.force_authenticate(user=self.owner)
        response = self.client.post(
            reverse("institution-student-attendance-bulk-save"),
            {
                "date": date.today().isoformat(),
                "records": [
                    {"enrollment_id": first_enrollment.id, "status": "P"},
                    {"enrollment_id": second_enrollment.id, "status": "L"},
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["saved_count"], 2)
        self.assertEqual(
            StudentAttendance.objects.get(
                enrollment=first_enrollment,
                date=date.today(),
            ).status,
            "P",
        )
        self.assertEqual(
            StudentAttendance.objects.get(
                enrollment=second_enrollment,
                date=date.today(),
            ).status,
            "L",
        )

    def test_department_admin_bulk_attendance_requires_permission(self):
        from datetime import date

        admin, _department = self._create_department_admin_for_access_test()
        self.client.force_authenticate(user=admin)

        response = self.client.post(
            reverse("institution-student-attendance-bulk-save"),
            {
                "date": date.today().isoformat(),
                "records": [{"enrollment_id": 999999, "status": "P"}],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403, response.data)

    def test_department_admin_can_bulk_save_attendance_in_assigned_department(self):
        from datetime import date
        from institution.models import StudentAttendance

        admin, department = self._create_department_admin_for_access_test(
            can_manage_attendance=True
        )
        _exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        enrollment.department = department
        enrollment.save(update_fields=["department"])

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-student-attendance-bulk-save"),
            {
                "date": date.today().isoformat(),
                "records": [{"enrollment_id": enrollment.id, "status": "A"}],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(
            StudentAttendance.objects.filter(
                enrollment=enrollment,
                date=date.today(),
                status="A",
            ).exists()
        )

    def test_department_admin_bulk_save_rejects_other_department_atomically(self):
        from datetime import date
        from institution.models import (
            Student,
            StudentEnrollment,
            StudentAttendance,
        )

        admin, assigned_department = self._create_department_admin_for_access_test(
            can_manage_attendance=True
        )
        _exam_subject, allowed_enrollment = self._create_exam_subject_and_enrollment()
        allowed_enrollment.department = assigned_department
        allowed_enrollment.save(update_fields=["department"])

        other_department = self._create_extra_department_for_access_test()
        other_student = Student.objects.create(
            global_student_id="RST-BULK-OTHER",
            name="Other Department Bulk Student",
        )
        restricted_enrollment = StudentEnrollment.objects.create(
            student=other_student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            department=other_department,
            roll="3",
        )

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-student-attendance-bulk-save"),
            {
                "date": date.today().isoformat(),
                "records": [
                    {"enrollment_id": allowed_enrollment.id, "status": "P"},
                    {"enrollment_id": restricted_enrollment.id, "status": "A"},
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 404, response.data)
        self.assertFalse(
            StudentAttendance.objects.filter(
                enrollment__in=[allowed_enrollment, restricted_enrollment],
                date=date.today(),
            ).exists()
        )

    def test_department_admin_can_save_marks_in_assigned_department(self):
        from institution.models import (
            InstitutionDepartmentSettings,
            InstitutionExamMark,
        )

        admin, department = self._create_department_admin_for_access_test()
        InstitutionDepartmentSettings.objects.update_or_create(
            institution=self.institution,
            department=department,
            defaults={"can_manage_marks": True},
        )
        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        enrollment.department = department
        enrollment.save(update_fields=["department"])

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            reverse("institution-exam-marks", args=[exam_subject.id]),
            {
                "enrollment_id": enrollment.id,
                "marks_obtained": "75",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(
            InstitutionExamMark.objects.filter(
                exam_subject=exam_subject,
                enrollment=enrollment,
                marks_obtained=75,
            ).exists()
        )

    def test_department_admin_can_access_results_for_assigned_department(self):
        from institution.models import InstitutionDepartmentSettings

        admin, department = self._create_department_admin_for_access_test()
        InstitutionDepartmentSettings.objects.update_or_create(
            institution=self.institution,
            department=department,
            defaults={"can_manage_results": True},
        )
        exam_subject, enrollment = self._create_exam_subject_and_enrollment()
        enrollment.department = department
        enrollment.save(update_fields=["department"])

        self.client.force_authenticate(user=admin)
        response = self.client.get(
            reverse("institution-exam-results", args=[exam_subject.exam_id])
        )

        self.assertEqual(response.status_code, 200, response.data)
        returned_ids = {
            item["enrollment_id"] for item in response.data["results"]
        }
        self.assertIn(enrollment.id, returned_ids)

    def test_department_grade_scales_are_isolated_from_owner(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
            InstitutionGradeScale,
            InstitutionGradeScaleVersion,
        )

        department = Department.objects.create(name="Grade Isolation Department")
        self.institution.departments.add(department)
        admin = UserIdentity.objects.create(
            email="grade-isolation-admin@example.com",
            username="grade_isolation_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_grade=True,
        )

        owner_create = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Owner Only Scale", "is_default": True},
            format="json",
        )
        self.assertEqual(owner_create.status_code, 201, owner_create.data)
        owner_scale_id = owner_create.data["id"]
        owner_scale = InstitutionGradeScale.objects.get(id=owner_scale_id)
        owner_active_version_id = owner_scale.active_version_id

        owner_ranges_v1 = [
            {"grade_name": "A", "min_percentage": "80.00", "max_percentage": "100.00", "grade_point": "5.00"},
            {"grade_name": "B", "min_percentage": "60.00", "max_percentage": "79.99", "grade_point": "4.00"},
            {"grade_name": "F", "min_percentage": "0.00", "max_percentage": "59.99", "grade_point": "0.00"},
        ]
        owner_version1_response = self.client.post(
            reverse("institution-grade-scale-versions", args=[owner_scale_id]),
            {
                "name": "Owner Only Scale",
                "maximum_gpa": "5.00",
                "ranges": owner_ranges_v1,
            },
            format="json",
        )
        self.assertEqual(
            owner_version1_response.status_code, 201, owner_version1_response.data
        )
        owner_version1_id = owner_version1_response.data["version"]["id"]
        owner_scale.refresh_from_db()
        owner_active_version_id = owner_scale.active_version_id

        self.client.force_authenticate(user=admin)
        department_list = self.client.get(reverse("institution-grade-scales"))
        self.assertEqual(department_list.status_code, 200, department_list.data)
        inherited_owner_scale = next(
            item for item in department_list.data["results"]
            if item["name"] == "Owner Only Scale"
        )
        self.assertTrue(inherited_owner_scale["is_inherited"])

        department_create = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Department Only Scale", "is_default": True},
            format="json",
        )
        self.assertEqual(
            department_create.status_code, 201, department_create.data
        )
        department_scale_id = department_create.data["id"]

        version_response = self.client.post(
            reverse(
                "institution-grade-scale-versions",
                args=[department_scale_id],
            ),
            {
                "name": "Department Only Scale",
                "maximum_gpa": "5.00",
                "ranges": [
                    {
                        "grade_name": "A",
                        "min_percentage": "80.00",
                        "max_percentage": "100.00",
                        "grade_point": "5.00",
                    },
                    {
                        "grade_name": "B",
                        "min_percentage": "60.00",
                        "max_percentage": "79.99",
                        "grade_point": "4.00",
                    },
                    {
                        "grade_name": "F",
                        "min_percentage": "0.00",
                        "max_percentage": "59.99",
                        "grade_point": "0.00",
                    },
                ],
            },
            format="json",
        )
        self.assertEqual(version_response.status_code, 201, version_response.data)
        version1_id = version_response.data["version"]["id"]
        self.assertEqual(version_response.data["version"]["version_number"], 1)

        changed_ranges = [
            {
                "grade_name": "A",
                "min_percentage": "80.00",
                "max_percentage": "100.00",
                "grade_point": "5.00",
            },
            {
                "grade_name": "B",
                "min_percentage": "60.00",
                "max_percentage": "79.99",
                "grade_point": "4.50",
            },
            {
                "grade_name": "F",
                "min_percentage": "0.00",
                "max_percentage": "59.99",
                "grade_point": "0.00",
            },
        ]
        version2_response = self.client.post(
            reverse(
                "institution-grade-scale-versions",
                args=[department_scale_id],
            ),
            {
                "name": "Department Only Scale",
                "maximum_gpa": "5.00",
                "ranges": changed_ranges,
            },
            format="json",
        )
        self.assertEqual(
            version2_response.status_code, 201, version2_response.data
        )
        version2_id = version2_response.data["version"]["id"]
        self.assertEqual(version2_response.data["version"]["version_number"], 2)

        activate_response = self.client.post(
            reverse(
                "institution-grade-scale-activate-version",
                args=[department_scale_id, version1_id],
            ),
            format="json",
        )
        self.assertEqual(activate_response.status_code, 200, activate_response.data)

        department_scale = InstitutionGradeScale.objects.get(id=department_scale_id)
        self.assertEqual(department_scale.active_version_id, version1_id)
        self.assertEqual(
            InstitutionGradeScaleVersion.objects.filter(
                grade_scale_id=department_scale_id
            ).count(),
            2,
        )
        self.assertTrue(
            InstitutionGradeScaleVersion.objects.get(id=version1_id).is_active
        )
        self.assertFalse(
            InstitutionGradeScaleVersion.objects.get(id=version2_id).is_active
        )

        owner_scale.refresh_from_db()
        self.assertEqual(owner_scale.name, "Owner Only Scale")
        self.assertEqual(owner_scale.active_version_id, owner_active_version_id)
        self.assertEqual(
            InstitutionGradeScaleVersion.objects.filter(
                grade_scale=owner_scale
            ).count(),
            1,
        )
        self.assertTrue(
            InstitutionGradeScaleVersion.objects.get(
                id=owner_version1_id
            ).is_active
        )

        self.client.force_authenticate(user=self.owner)
        owner_version2_ranges = [
            {"grade_name": "A", "min_percentage": "80.00", "max_percentage": "100.00", "grade_point": "5.00"},
            {"grade_name": "B", "min_percentage": "60.00", "max_percentage": "79.99", "grade_point": "4.50"},
            {"grade_name": "F", "min_percentage": "0.00", "max_percentage": "59.99", "grade_point": "0.00"},
        ]
        owner_version2_response = self.client.post(
            reverse("institution-grade-scale-versions", args=[owner_scale_id]),
            {
                "name": "Owner Only Scale",
                "maximum_gpa": "5.00",
                "ranges": owner_version2_ranges,
            },
            format="json",
        )
        self.assertEqual(
            owner_version2_response.status_code, 201, owner_version2_response.data
        )
        self.assertEqual(
            owner_version2_response.data["version"]["version_number"], 2
        )
        owner_scale.refresh_from_db()
        self.assertNotEqual(owner_scale.active_version_id, owner_version1_id)

        self.client.force_authenticate(user=admin)
        own_department_list = self.client.get(reverse("institution-grade-scales"))
        self.assertEqual(own_department_list.status_code, 200, own_department_list.data)
        own_scale_payload = next(
            item for item in own_department_list.data["results"]
            if item["name"] == "Department Only Scale"
        )
        self.assertFalse(own_scale_payload["is_inherited"])
        own_b_grade = next(
            item for item in own_scale_payload["ranges"]
            if item["grade_name"] == "B"
        )
        self.assertEqual(own_b_grade["grade_point"], "4.00")

        fallback_department = Department.objects.create(
            name="Grade Fallback Department"
        )
        self.institution.departments.add(fallback_department)
        fallback_admin = UserIdentity.objects.create(
            email="grade-fallback-admin@example.com",
            username="grade_fallback_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=fallback_department,
            identity=fallback_admin,
            assigned_by=self.owner,
        )

        self.client.force_authenticate(user=fallback_admin)
        fallback_list = self.client.get(reverse("institution-grade-scales"))
        self.assertEqual(fallback_list.status_code, 200, fallback_list.data)
        fallback_scale = next(
            item for item in fallback_list.data["results"]
            if item["name"] == "Owner Only Scale"
        )
        self.assertTrue(fallback_scale["is_inherited"])
        fallback_b_grade = next(
            item for item in fallback_scale["ranges"]
            if item["grade_name"] == "B"
        )
        self.assertEqual(fallback_b_grade["grade_point"], "4.50")

        self.client.force_authenticate(user=self.owner)
        owner_list = self.client.get(reverse("institution-grade-scales"))
        self.assertEqual(owner_list.status_code, 200, owner_list.data)
        self.assertTrue(
            any(
                item["name"] == "Owner Only Scale"
                for item in owner_list.data["results"]
            )
        )
        self.assertFalse(
            any(
                item["name"] == "Department Only Scale"
                for item in owner_list.data["results"]
            )
        )

    def test_department_grade_scale_reset_preserves_history_and_inherits_owner(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
            InstitutionGradeScale,
            InstitutionGradeScaleVersion,
        )

        department = Department.objects.create(name="Grade Reset Department")
        self.institution.departments.add(department)
        admin = UserIdentity.objects.create(
            email="grade-reset-admin@example.com",
            username="grade_reset_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )
        settings = InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_grade=False,
        )

        owner_create = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Reset Owner Default", "is_default": True},
            format="json",
        )
        self.assertEqual(owner_create.status_code, 201, owner_create.data)
        owner_scale = InstitutionGradeScale.objects.get(id=owner_create.data["id"])

        ranges_v1 = [
            {"grade_name": "A", "min_percentage": "80.00", "max_percentage": "100.00", "grade_point": "5.00"},
            {"grade_name": "B", "min_percentage": "60.00", "max_percentage": "79.99", "grade_point": "4.00"},
            {"grade_name": "F", "min_percentage": "0.00", "max_percentage": "59.99", "grade_point": "0.00"},
        ]
        owner_version = self.client.post(
            reverse("institution-grade-scale-versions", args=[owner_scale.id]),
            {
                "name": "Reset Owner Default",
                "maximum_gpa": "5.00",
                "ranges": ranges_v1,
            },
            format="json",
        )
        self.assertEqual(owner_version.status_code, 201, owner_version.data)

        self.client.force_authenticate(user=admin)
        denied = self.client.post(
            reverse("institution-grade-scales-reset"),
            {},
            format="json",
        )
        self.assertEqual(denied.status_code, 403, denied.data)

        settings.can_manage_grade = True
        settings.save(update_fields=["can_manage_grade"])

        department_create = self.client.post(
            reverse("institution-grade-scales"),
            {"name": "Reset Department Custom", "is_default": True},
            format="json",
        )
        self.assertEqual(department_create.status_code, 201, department_create.data)
        department_scale = InstitutionGradeScale.objects.get(id=department_create.data["id"])

        first_version = self.client.post(
            reverse("institution-grade-scale-versions", args=[department_scale.id]),
            {
                "name": "Reset Department Custom",
                "maximum_gpa": "5.00",
                "ranges": ranges_v1,
            },
            format="json",
        )
        self.assertEqual(first_version.status_code, 201, first_version.data)

        ranges_v2 = [
            {"grade_name": "A", "min_percentage": "80.00", "max_percentage": "100.00", "grade_point": "5.00"},
            {"grade_name": "B", "min_percentage": "60.00", "max_percentage": "79.99", "grade_point": "4.50"},
            {"grade_name": "F", "min_percentage": "0.00", "max_percentage": "59.99", "grade_point": "0.00"},
        ]
        second_version = self.client.post(
            reverse("institution-grade-scale-versions", args=[department_scale.id]),
            {
                "name": "Reset Department Custom",
                "maximum_gpa": "5.00",
                "ranges": ranges_v2,
            },
            format="json",
        )
        self.assertEqual(second_version.status_code, 201, second_version.data)

        reset_response = self.client.post(
            reverse("institution-grade-scales-reset"),
            {},
            format="json",
        )
        self.assertEqual(reset_response.status_code, 200, reset_response.data)
        self.assertTrue(reset_response.data["inherited"])
        self.assertEqual(reset_response.data["owner_grade_scale_id"], owner_scale.id)

        department_scale.refresh_from_db()
        self.assertFalse(department_scale.is_active)
        self.assertFalse(department_scale.is_default)
        self.assertEqual(
            InstitutionGradeScaleVersion.objects.filter(
                grade_scale=department_scale
            ).count(),
            2,
        )
        self.assertEqual(
            InstitutionGradeScaleVersion.objects.filter(
                grade_scale=department_scale,
                version_number__in=[1, 2],
            ).count(),
            2,
        )

        department_list = self.client.get(reverse("institution-grade-scales"))
        self.assertEqual(department_list.status_code, 200, department_list.data)
        inherited = next(
            item for item in department_list.data["results"]
            if item["id"] == owner_scale.id
        )
        self.assertTrue(inherited["is_inherited"])

        owner_scale.refresh_from_db()
        self.assertTrue(owner_scale.is_active)
        self.assertTrue(owner_scale.is_default)
        self.assertEqual(owner_scale.active_version_id, owner_version.data["active_version_id"])

    def test_department_result_period_settings_respect_permission_and_scope(self):
        from institution.models import (
            Department,
            InstitutionDepartmentAdmin,
            InstitutionDepartmentSettings,
        )

        department = Department.objects.create(name="Period Isolation Department")
        self.institution.departments.add(department)
        admin = UserIdentity.objects.create(
            email="period-isolation-admin@example.com",
            username="period_isolation_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )
        settings = InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_academic_periods=False,
        )
        url = reverse("institution-result-period-settings")

        owner_save = self.client.put(
            url,
            {"years": ["1st Year"], "semesters": ["1st Semester"]},
            format="json",
        )
        self.assertEqual(owner_save.status_code, 200, owner_save.data)

        self.client.force_authenticate(user=admin)
        department_get = self.client.get(url)
        self.assertEqual(department_get.status_code, 200, department_get.data)
        self.assertEqual(department_get.data, {"years": [], "semesters": []})

        denied_save = self.client.put(
            url,
            {"years": ["2nd Year"], "semesters": ["2nd Semester"]},
            format="json",
        )
        self.assertEqual(denied_save.status_code, 403, denied_save.data)

        settings.can_manage_academic_periods = True
        settings.save(update_fields=["can_manage_academic_periods"])
        department_save = self.client.put(
            url,
            {"years": ["2nd Year"], "semesters": ["2nd Semester"]},
            format="json",
        )
        self.assertEqual(department_save.status_code, 200, department_save.data)

        department_get = self.client.get(url)
        self.assertEqual(department_get.status_code, 200, department_get.data)
        self.assertEqual(department_get.data["years"], ["2nd Year"])
        self.assertEqual(department_get.data["semesters"], ["2nd Semester"])

        self.client.force_authenticate(user=self.owner)
        owner_get = self.client.get(url)
        self.assertEqual(owner_get.status_code, 200, owner_get.data)
        self.assertEqual(owner_get.data["years"], ["1st Year"])
        self.assertEqual(owner_get.data["semesters"], ["1st Semester"])

    def test_department_admin_can_view_sessions_but_cannot_manage_them(self):
        from institution.models import Department, InstitutionDepartmentAdmin

        department = Department.objects.create(
            name="Academic Sessions Access Department"
        )
        self.institution.departments.add(department)

        admin = UserIdentity.objects.create(
            email="academic-sessions-admin@example.com",
            username="academic_sessions_admin",
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )

        url = reverse("institution-academic-sessions")

        owner_response = self.client.get(url)
        self.assertEqual(owner_response.status_code, 200, owner_response.data)
        self.assertEqual(owner_response.data["count"], 1)

        self.client.force_authenticate(user=admin)
        admin_response = self.client.get(url)
        self.assertEqual(admin_response.status_code, 200, admin_response.data)
        self.assertEqual(admin_response.data["count"], 1)
        self.assertEqual(admin_response.data["results"][0]["id"], self.session.id)

        denied_create = self.client.post(url, {}, format="json")
        self.assertEqual(denied_create.status_code, 403, denied_create.data)


    def test_academic_attendance_integration_on_uses_saved_records_only(self):
        from datetime import date
        from institution.models import (
            InstitutionAcademicData,
            InstitutionAttendanceSettings,
            Student,
            StudentEnrollment,
            StudentAttendance,
        )

        InstitutionAttendanceSettings.objects.update_or_create(
            institution=self.institution,
            defaults={"student_attendance_enabled": True},
        )

        session_fields = {
            field.name for field in self.session._meta.fields
        }
        if "is_active" in session_fields:
            StudentEnrollment.objects.none()  # Keep setup isolated.
            type(self.session).objects.filter(pk=self.session.pk).update(
                is_active=True
            )

        records = [
            ("RST-INT-ON-001", "Male", "P"),
            ("RST-INT-ON-002", "Male", "A"),
            ("RST-INT-ON-003", "Female", "L"),
            ("RST-INT-ON-004", "Female", None),
        ]

        for index, (student_id, gender, attendance_status) in enumerate(records, 1):
            student = Student.objects.create(
                global_student_id=student_id,
                name=f"Integration Student {index}",
                gender=gender,
            )
            enrollment = StudentEnrollment.objects.create(
                student=student,
                institution=self.institution,
                academic_session=self.session,
                class_name=self.level.name,
                roll=str(index),
            )

            if attendance_status:
                StudentAttendance.objects.create(
                    enrollment=enrollment,
                    date=date.today(),
                    status=attendance_status,
                )

        response = self.client.post(
            reverse("institution-academic-data"),
            {
                "date": date.today().isoformat(),
                "category": "Students",
                "total": 4,
                "male": 2,
                "female": 2,
                "male_present": 99,
                "male_leave": 99,
                "female_present": 99,
                "female_leave": 99,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["present"], 1)
        self.assertEqual(response.data["leave"], 1)
        self.assertEqual(response.data["absent"], 1)
        self.assertEqual(response.data["male_present"], 1)
        self.assertEqual(response.data["male_leave"], 0)
        self.assertEqual(response.data["female_present"], 0)
        self.assertEqual(response.data["female_leave"], 1)

        saved = InstitutionAcademicData.objects.get(
            institution=self.institution,
            date=date.today(),
            category="Students",
        )
        self.assertEqual(saved.total, 4)
        self.assertEqual(saved.male, 2)
        self.assertEqual(saved.female, 2)

        # Attendance aggregates must not be duplicated in Academic storage.
        self.assertEqual(saved.male_present, 0)
        self.assertEqual(saved.male_leave, 0)
        self.assertEqual(saved.female_present, 0)
        self.assertEqual(saved.female_leave, 0)
        self.assertEqual(saved.present, 0)
        self.assertEqual(saved.leave, 0)
        self.assertEqual(saved.absent, 0)

        get_response = self.client.get(
            reverse("institution-academic-data"),
            {"date": date.today().isoformat(), "category": "Students"},
        )
        self.assertEqual(get_response.status_code, 200, get_response.data)
        self.assertTrue(get_response.data["student_attendance_enabled"])
        self.assertEqual(len(get_response.data["results"]), 1)
        self.assertEqual(get_response.data["results"][0]["present"], 1)
        self.assertEqual(get_response.data["results"][0]["leave"], 1)
        self.assertEqual(get_response.data["results"][0]["absent"], 1)

    def test_academic_attendance_integration_on_reads_live_attendance(self):
        from datetime import date
        from institution.models import (
            InstitutionAcademicData,
            InstitutionAttendanceSettings,
            Student,
            StudentEnrollment,
            StudentAttendance,
        )

        InstitutionAttendanceSettings.objects.update_or_create(
            institution=self.institution,
            defaults={"student_attendance_enabled": True},
        )

        student = Student.objects.create(
            global_student_id="RST-INT-LIVE-001",
            name="Live Attendance Student",
            gender="Male",
        )
        enrollment = StudentEnrollment.objects.create(
            student=student,
            institution=self.institution,
            academic_session=self.session,
            class_name=self.level.name,
            roll="LIVE-1",
        )
        attendance = StudentAttendance.objects.create(
            enrollment=enrollment,
            date=date.today(),
            status="P",
        )

        academic = InstitutionAcademicData.objects.create(
            institution=self.institution,
            date=date.today(),
            category="Students",
            total=1,
            male=1,
            female=0,
            male_present=7,
            present=7,
            absent=0,
        )

        url = reverse("institution-academic-data")
        params = {"date": date.today().isoformat(), "category": "Students"}

        first_response = self.client.get(url, params)
        self.assertEqual(first_response.status_code, 200, first_response.data)
        first_entry = first_response.data["results"][0]
        self.assertEqual(first_entry["present"], 1)

        attendance.status = "A"
        attendance.save(update_fields=["status"])

        second_response = self.client.get(url, params)
        self.assertEqual(second_response.status_code, 200, second_response.data)
        second_entry = second_response.data["results"][0]
        self.assertEqual(second_entry["present"], 0)
        self.assertEqual(second_entry["absent"], 1)

        academic.refresh_from_db()
        self.assertEqual(academic.male_present, 7)
        self.assertEqual(academic.present, 7)

    def test_academic_attendance_integration_off_preserves_manual_entry(self):
        from datetime import date
        from institution.models import (
            InstitutionAcademicData,
            InstitutionAttendanceSettings,
        )

        InstitutionAttendanceSettings.objects.update_or_create(
            institution=self.institution,
            defaults={"student_attendance_enabled": False},
        )

        response = self.client.post(
            reverse("institution-academic-data"),
            {
                "date": date.today().isoformat(),
                "category": "Students",
                "total": 3,
                "male": 2,
                "female": 1,
                "male_present": 1,
                "male_leave": 0,
                "female_present": 1,
                "female_leave": 0,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["present"], 2)
        self.assertEqual(response.data["leave"], 0)
        self.assertEqual(response.data["absent"], 1)

        saved = InstitutionAcademicData.objects.get(
            institution=self.institution,
            date=date.today(),
            category="Students",
        )
        self.assertEqual(saved.male_present, 1)
        self.assertEqual(saved.female_present, 1)
        self.assertEqual(saved.present, 2)
        self.assertEqual(saved.absent, 1)

        get_response = self.client.get(
            reverse("institution-academic-data"),
            {"date": date.today().isoformat(), "category": "Students"},
        )
        self.assertEqual(get_response.status_code, 200, get_response.data)
        self.assertFalse(get_response.data["student_attendance_enabled"])
        self.assertEqual(get_response.data["results"][0]["present"], 2)
        self.assertEqual(get_response.data["results"][0]["absent"], 1)


    def test_staff_academic_integration_uses_both_profile_sources(self):
        from datetime import date
        from institution.models import (
            InstitutionAcademicData,
            InstitutionAttendanceSettings,
            InstitutionStaffAttendance,
            InstitutionStaffService,
            UnclaimedPerson,
        )

        today = date.today()
        InstitutionAttendanceSettings.objects.update_or_create(
            institution=self.institution,
            defaults={"staff_attendance_enabled": True},
        )

        def create_service(username, person_type):
            identity = UserIdentity.objects.create(
                email=f"{username}@example.com",
                username=username,
            )
            return InstitutionStaffService.objects.create(
                institution=self.institution,
                identity=identity,
                person_type=person_type,
                designation="Test Designation",
                joining_date=date(2020, 1, 1),
            )

        teacher_present = create_service("staff_teacher_present", "TEACHER")
        teacher_absent = create_service("staff_teacher_absent", "TEACHER")
        teacher_leave = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Teacher Leave",
            person_type="TEACHER",
            designation="Assistant Teacher",
            joining_date=date(2020, 1, 1),
        )

        staff_present = create_service("staff_member_present", "STAFF")
        staff_absent = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Staff Without Attendance",
            person_type="STAFF",
            designation="Office Assistant",
            joining_date=date(2020, 1, 1),
        )

        InstitutionStaffAttendance.objects.create(
            staff_service=teacher_present,
            date=today,
            status="P",
        )
        InstitutionStaffAttendance.objects.create(
            unclaimed_person=teacher_leave,
            date=today,
            status="L",
        )
        InstitutionStaffAttendance.objects.create(
            staff_service=staff_present,
            date=today,
            status="P",
        )

        manual_teacher = InstitutionAcademicData.objects.create(
            institution=self.institution,
            date=today,
            category="Teachers",
            total=99,
            present=88,
        )
        manual_staff = InstitutionAcademicData.objects.create(
            institution=self.institution,
            date=today,
            category="Staff",
            total=77,
            present=66,
        )

        response = self.client.get(
            reverse("institution-academic-data"),
            {"date": today.isoformat()},
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["staff_attendance_enabled"])

        results = {
            item["category"]: item
            for item in response.data["results"]
        }
        teachers = results["Teachers"]
        staff = results["Staff"]

        self.assertEqual(
            (teachers["total"], teachers["present"], teachers["leave"], teachers["absent"]),
            (3, 1, 1, 1),
        )
        self.assertEqual(
            (staff["total"], staff["present"], staff["leave"], staff["absent"]),
            (2, 1, 0, 1),
        )

        for item in (teachers, staff):
            self.assertEqual(item["male"], 0)
            self.assertEqual(item["female"], 0)
            self.assertEqual(item["male_present"], 0)
            self.assertEqual(item["female_present"], 0)

        manual_teacher.refresh_from_db()
        manual_staff.refresh_from_db()
        self.assertEqual(manual_teacher.total, 99)
        self.assertEqual(manual_teacher.present, 88)
        self.assertEqual(manual_staff.total, 77)
        self.assertEqual(manual_staff.present, 66)

    def test_staff_academic_integration_blocks_manual_teacher_and_staff_entries(self):
        from datetime import date
        from institution.models import InstitutionAttendanceSettings

        InstitutionAttendanceSettings.objects.update_or_create(
            institution=self.institution,
            defaults={"staff_attendance_enabled": True},
        )

        url = reverse("institution-academic-data")
        for category in ("Teachers", "Staff"):
            response = self.client.post(
                url,
                {
                    "date": date.today().isoformat(),
                    "category": category,
                    "total": 1,
                    "male": 0,
                    "female": 0,
                },
                format="json",
            )
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn("Staff Attendance Integration", response.data["detail"])

    def test_staff_academic_manual_data_remains_available_when_integration_is_off(self):
        from datetime import date
        from institution.models import (
            InstitutionAcademicData,
            InstitutionAttendanceSettings,
        )

        today = date.today()
        InstitutionAttendanceSettings.objects.update_or_create(
            institution=self.institution,
            defaults={"staff_attendance_enabled": False},
        )

        saved = InstitutionAcademicData.objects.create(
            institution=self.institution,
            date=today,
            category="Teachers",
            total=12,
            present=8,
            leave=1,
            absent=3,
        )

        response = self.client.get(
            reverse("institution-academic-data"),
            {"date": today.isoformat(), "category": "Teachers"},
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["staff_attendance_enabled"])
        self.assertEqual(len(response.data["results"]), 1)

        result = response.data["results"][0]
        self.assertEqual(result["total"], 12)
        self.assertEqual(result["present"], 8)
        self.assertEqual(result["leave"], 1)
        self.assertEqual(result["absent"], 3)

        saved.refresh_from_db()
        self.assertEqual(saved.total, 12)
        self.assertEqual(saved.present, 8)
        self.assertEqual(saved.leave, 1)
        self.assertEqual(saved.absent, 3)

    def test_student_integration_on_keeps_manual_teacher_and_staff_attendance(self):
        from datetime import date
        from institution.models import (
            InstitutionAcademicData,
            InstitutionAttendanceSettings,
        )

        today = date.today()
        InstitutionAttendanceSettings.objects.update_or_create(
            institution=self.institution,
            defaults={
                "student_attendance_enabled": True,
                "staff_attendance_enabled": False,
            },
        )

        for category in ("Teachers", "Staff"):
            response = self.client.post(
                reverse("institution-academic-data"),
                {
                    "date": today.isoformat(),
                    "category": category,
                    "total": 10,
                    "male": 6,
                    "female": 4,
                    "male_present": 4,
                    "male_leave": 1,
                    "female_present": 2,
                    "female_leave": 1,
                },
                format="json",
            )
            self.assertEqual(response.status_code, 201, response.data)

            saved = InstitutionAcademicData.objects.get(
                institution=self.institution,
                date=today,
                category=category,
            )
            self.assertEqual(saved.present, 6)
            self.assertEqual(saved.leave, 2)
            self.assertEqual(saved.absent, 2)

            get_response = self.client.get(
                reverse("institution-academic-data"),
                {"date": today.isoformat(), "category": category},
            )
            self.assertEqual(get_response.status_code, 200, get_response.data)
            result = get_response.data["results"][0]
            self.assertEqual(result["present"], 6)
            self.assertEqual(result["leave"], 2)
            self.assertEqual(result["absent"], 2)

    def test_staff_integration_on_keeps_manual_student_attendance(self):
        from datetime import date
        from institution.models import (
            InstitutionAcademicData,
            InstitutionAttendanceSettings,
        )

        today = date.today()
        InstitutionAttendanceSettings.objects.update_or_create(
            institution=self.institution,
            defaults={
                "student_attendance_enabled": False,
                "staff_attendance_enabled": True,
            },
        )

        student_response = self.client.post(
            reverse("institution-academic-data"),
            {
                "date": today.isoformat(),
                "category": "Students",
                "total": 10,
                "male": 6,
                "female": 4,
                "male_present": 4,
                "male_leave": 1,
                "female_present": 2,
                "female_leave": 1,
            },
            format="json",
        )
        self.assertEqual(student_response.status_code, 201, student_response.data)
        self.assertEqual(student_response.data["present"], 6)
        self.assertEqual(student_response.data["leave"], 2)
        self.assertEqual(student_response.data["absent"], 2)

        saved = InstitutionAcademicData.objects.get(
            institution=self.institution,
            date=today,
            category="Students",
        )
        self.assertEqual(saved.present, 6)
        self.assertEqual(saved.leave, 2)
        self.assertEqual(saved.absent, 2)

        get_response = self.client.get(
            reverse("institution-academic-data"),
            {"date": today.isoformat(), "category": "Students"},
        )
        self.assertEqual(get_response.status_code, 200, get_response.data)
        self.assertEqual(get_response.data["results"][0]["present"], 6)

        for category in ("Teachers", "Staff"):
            response = self.client.post(
                reverse("institution-academic-data"),
                {
                    "date": today.isoformat(),
                    "category": category,
                    "total": 1,
                    "male": 1,
                    "female": 0,
                    "male_present": 1,
                    "male_leave": 0,
                    "female_present": 0,
                    "female_leave": 0,
                },
                format="json",
            )
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn("Staff Attendance Integration", response.data["detail"])

    def _create_extra_department_for_access_test(self):
        from institution.models import Department

        department = Department.objects.create(
            name="Other Access Test Department"
        )
        self.institution.departments.add(department)
        return department


class StudentSubjectAPITests(APITestCase):
    def setUp(self):
        from institution.models import StudentSubject

        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(name="Student Subject Test Region")
        country = country_model.objects.create(
            region=region,
            name="Student Subject Test Country",
            code="SST",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Student Subject Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Student Subject Test Type",
        )

        self.owner = UserIdentity.objects.create(
            email="student-subject-owner@example.com",
            username="student_subject_owner",
        )
        self.other_owner = UserIdentity.objects.create(
            email="student-subject-other@example.com",
            username="student_subject_other",
        )
        self.admin = UserIdentity.objects.create(
            email="student-subject-admin@example.com",
            username="student_subject_admin",
            is_staff=True,
        )

        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Student Subject Test Institution",
            institution_type=institution_type,
            country=country,
        )
        self.other_institution = InstitutionProfile.objects.create(
            identity=self.other_owner,
            institution_name="Other Student Subject Institution",
            institution_type=institution_type,
            country=country,
        )

        self.list_url = reverse("institution-student-subjects")
        self.detail_url = lambda subject_id: reverse(
            "institution-student-subject-detail",
            kwargs={"student_subject_id": subject_id},
        )
        self.StudentSubject = StudentSubject

    def test_owner_can_create_global_subject(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.list_url,
            {"name": "Bangla", "code": "BAN"},
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        subject = self.StudentSubject.objects.get(id=response.data["id"])
        self.assertIsNone(subject.institution_id)
        self.assertEqual(subject.created_by, self.owner)
        self.assertEqual(subject.name, "Bangla")
        self.assertEqual(response.data["scope"], "global")

    def test_admin_can_create_global_subject(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            self.list_url,
            {"name": "Global Mathematics", "code": "GM"},
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        subject = self.StudentSubject.objects.get(id=response.data["id"])
        self.assertIsNone(subject.institution_id)
        self.assertEqual(subject.created_by, self.admin)

    def test_owner_cannot_rename_global_subject_even_if_owner_created_it(self):
        subject = self.StudentSubject.objects.create(
            name="Science",
            institution=None,
            created_by=self.owner,
        )
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.detail_url(subject.id),
            {"name": "General Science"},
            format="json",
        )

        self.assertEqual(response.status_code, 403, response.data)
        subject.refresh_from_db()
        self.assertEqual(subject.name, "Science")

    def test_owner_cannot_deactivate_global_subject(self):
        subject = self.StudentSubject.objects.create(
            name="Global History",
            institution=None,
            created_by=self.owner,
        )
        self.client.force_authenticate(user=self.owner)

        response = self.client.patch(
            self.detail_url(subject.id),
            {"is_active": False},
            format="json",
        )

        self.assertEqual(response.status_code, 403, response.data)
        subject.refresh_from_db()
        self.assertTrue(subject.is_active)

    def test_admin_can_rename_global_subject_without_changing_id(self):
        subject = self.StudentSubject.objects.create(
            name="Bangla",
            institution=None,
            created_by=self.owner,
        )
        original_id = subject.id
        self.client.force_authenticate(user=self.admin)

        response = self.client.patch(
            self.detail_url(subject.id),
            {"name": "Bengali Language"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        subject.refresh_from_db()
        self.assertEqual(subject.id, original_id)
        self.assertEqual(subject.name, "Bengali Language")

    def test_admin_can_deactivate_global_subject(self):
        subject = self.StudentSubject.objects.create(
            name="Global Geography",
            institution=None,
            created_by=self.owner,
        )
        self.client.force_authenticate(user=self.admin)

        response = self.client.patch(
            self.detail_url(subject.id),
            {"is_active": False},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        subject.refresh_from_db()
        self.assertFalse(subject.is_active)

    def test_duplicate_global_subject_name_is_rejected_case_insensitively(self):
        self.StudentSubject.objects.create(
            name="Bangla",
            institution=None,
            created_by=self.owner,
        )
        self.client.force_authenticate(user=self.other_owner)

        response = self.client.post(
            self.list_url,
            {"name": "BANGLA", "code": "BAN"},
            format="json",
        )

        self.assertEqual(response.status_code, 409, response.data)
        self.assertEqual(
            self.StudentSubject.objects.filter(name__iexact="Bangla").count(),
            1,
        )

    def test_owner_can_list_global_subjects_created_by_others(self):
        subject = self.StudentSubject.objects.create(
            name="Global English",
            institution=None,
            created_by=self.admin,
        )
        self.client.force_authenticate(user=self.other_owner)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200, response.data)
        returned_ids = [item["id"] for item in response.data["results"]]
        self.assertIn(subject.id, returned_ids)

    def test_unauthenticated_request_is_rejected(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.list_url)

        self.assertIn(response.status_code, (401, 403))


    def test_admin_can_delete_global_subject(self):
        subject = self.StudentSubject.objects.create(
            name="Global Biology",
            institution=None,
            created_by=self.owner,
        )
        subject_id = subject.id
        self.client.force_authenticate(user=self.admin)

        response = self.client.delete(self.detail_url(subject_id))

        self.assertEqual(response.status_code, 204)
        self.assertFalse(
            self.StudentSubject.objects.filter(id=subject_id).exists()
        )

    def test_owner_cannot_delete_global_subject(self):
        subject = self.StudentSubject.objects.create(
            name="Global Physics",
            institution=None,
            created_by=self.owner,
        )
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(self.detail_url(subject.id))

        self.assertEqual(response.status_code, 403, response.data)
        self.assertTrue(
            self.StudentSubject.objects.filter(id=subject.id).exists()
        )


class InstitutionExamTypeAPITests(APITestCase):
    def setUp(self):
        from institution.models import (
            CentralExamType,
            InstitutionExamTypeSelection,
        )

        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model
        region = region_model.objects.create(name="Exam Type Test Region")
        country = country_model.objects.create(
            region=region,
            name="Exam Type Test Country",
            code="ETT",
        )
        group = InstitutionTypeGroup.objects.create(
            name="Exam Type Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Exam Type Test Institution Type",
        )

        self.owner = UserIdentity.objects.create(
            email="exam-type-owner@example.com",
            username="exam_type_owner",
        )
        self.other_owner = UserIdentity.objects.create(
            email="exam-type-other@example.com",
            username="exam_type_other",
        )
        self.admin = UserIdentity.objects.create(
            email="exam-type-admin@example.com",
            username="exam_type_admin",
            is_staff=True,
        )

        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Exam Type Test Institution",
            institution_type=institution_type,
            country=country,
        )
        self.other_institution = InstitutionProfile.objects.create(
            identity=self.other_owner,
            institution_name="Other Exam Type Institution",
            institution_type=institution_type,
            country=country,
        )

        self.url = reverse("institution-exam-types")
        self.CentralExamType = CentralExamType
        self.InstitutionExamTypeSelection = InstitutionExamTypeSelection

    def test_anonymous_user_cannot_create_global_exam_type(self):
        response = self.client.post(
            self.url,
            {"name": "Anonymous Exam Type"},
            format="json",
        )

        self.assertIn(response.status_code, (401, 403))
        self.assertFalse(
            self.CentralExamType.objects.filter(
                name="Anonymous Exam Type"
            ).exists()
        )

    def test_owner_can_select_existing_exam_type(self):
        exam_type = self.CentralExamType.objects.create(name="Annual Exam")
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            self.url,
            {"exam_type_id": exam_type.id},
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(
            self.InstitutionExamTypeSelection.objects.filter(
                institution=self.institution,
                exam_type=exam_type,
            ).exists()
        )

    def test_repeated_selection_does_not_create_duplicate(self):
        exam_type = self.CentralExamType.objects.create(name="Half Yearly Exam")
        self.client.force_authenticate(user=self.owner)

        first = self.client.post(
            self.url,
            {"exam_type_id": exam_type.id},
            format="json",
        )
        second = self.client.post(
            self.url,
            {"exam_type_id": exam_type.id},
            format="json",
        )

        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(
            self.InstitutionExamTypeSelection.objects.filter(
                institution=self.institution,
                exam_type=exam_type,
            ).count(),
            1,
        )

    def test_exam_type_selection_is_institution_specific(self):
        exam_type = self.CentralExamType.objects.create(name="Model Test")
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(
            self.url,
            {"exam_type_id": exam_type.id},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)

        self.client.force_authenticate(user=self.other_owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        item = next(
            result
            for result in response.data["results"]
            if result["id"] == exam_type.id
        )
        self.assertFalse(item["selected"])

    def test_owner_can_remove_only_their_selection(self):
        exam_type = self.CentralExamType.objects.create(name="Test Exam")
        self.InstitutionExamTypeSelection.objects.create(
            institution=self.institution,
            exam_type=exam_type,
        )
        self.InstitutionExamTypeSelection.objects.create(
            institution=self.other_institution,
            exam_type=exam_type,
        )
        self.client.force_authenticate(user=self.owner)

        response = self.client.delete(
            f"{self.url}?exam_type_id={exam_type.id}",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(
            self.InstitutionExamTypeSelection.objects.filter(
                institution=self.institution,
                exam_type=exam_type,
            ).exists()
        )
        self.assertTrue(
            self.InstitutionExamTypeSelection.objects.filter(
                institution=self.other_institution,
                exam_type=exam_type,
            ).exists()
        )


    def _create_department_admin(self, department, username):
        from institution.models import InstitutionDepartmentAdmin

        admin = UserIdentity.objects.create(
            email=f"{username}@example.com",
            username=username,
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=department,
            identity=admin,
            assigned_by=self.owner,
        )
        return admin

    def test_department_exam_type_selections_are_isolated(self):
        from institution.models import Department, InstitutionDepartmentSettings

        department_one = Department.objects.create(name="Exam Isolation Department One")
        department_two = Department.objects.create(name="Exam Isolation Department Two")
        self.institution.departments.add(department_one, department_two)

        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department_one,
            can_manage_exam_types=True,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department_two,
            can_manage_exam_types=True,
        )

        admin_one = self._create_department_admin(department_one, "exam_admin_one")
        admin_two = self._create_department_admin(department_two, "exam_admin_two")
        exam_type = self.CentralExamType.objects.create(name="Department Isolation Exam")

        self.client.force_authenticate(user=self.owner)
        owner_response = self.client.post(
            self.url, {"exam_type_id": exam_type.id}, format="json"
        )
        self.assertEqual(owner_response.status_code, 201, owner_response.data)

        self.client.force_authenticate(user=admin_one)
        response_one = self.client.post(
            self.url, {"exam_type_id": exam_type.id}, format="json"
        )
        self.assertEqual(response_one.status_code, 201, response_one.data)

        response_one = self.client.get(self.url)
        item_one = next(
            item for item in response_one.data["results"]
            if item["id"] == exam_type.id
        )
        self.assertTrue(item_one["selected"])

        self.client.force_authenticate(user=admin_two)
        response_two = self.client.get(self.url)
        item_two = next(
            item for item in response_two.data["results"]
            if item["id"] == exam_type.id
        )
        self.assertFalse(item_two["selected"])

        self.assertEqual(
            self.InstitutionExamTypeSelection.objects.filter(
                institution=self.institution,
                exam_type=exam_type,
            ).count(),
            2,
        )

    def test_department_admin_without_permission_cannot_select_or_remove_exam_type(self):
        from institution.models import Department, InstitutionDepartmentSettings

        department = Department.objects.create(name="Exam Permission Restricted Department")
        self.institution.departments.add(department)
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_exam_types=False,
        )
        admin = self._create_department_admin(department, "exam_permission_admin")
        exam_type = self.CentralExamType.objects.create(name="Restricted Department Exam")
        selection = self.InstitutionExamTypeSelection.objects.create(
            institution=self.institution,
            department=department,
            exam_type=exam_type,
        )

        self.client.force_authenticate(user=admin)

        post_response = self.client.post(
            self.url, {"exam_type_id": exam_type.id}, format="json"
        )
        self.assertEqual(post_response.status_code, 403, post_response.data)

        delete_response = self.client.delete(
            f"{self.url}?exam_type_id={exam_type.id}"
        )
        self.assertEqual(delete_response.status_code, 403, delete_response.data)
        self.assertTrue(
            self.InstitutionExamTypeSelection.objects.filter(
                pk=selection.pk
            ).exists()
        )

    def test_department_admin_can_create_shared_exam_type_for_assigned_department(self):
        from institution.models import Department, InstitutionDepartmentSettings

        department = Department.objects.create(name="No Global Exam Creation Department")
        self.institution.departments.add(department)
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=department,
            can_manage_exam_types=True,
        )
        admin = self._create_department_admin(department, "exam_no_global_create_admin")

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            self.url, {"name": "Department Created Global Exam"}, format="json"
        )

        self.assertEqual(response.status_code, 201, response.data)
        exam_type = self.CentralExamType.objects.get(
            name="Department Created Global Exam"
        )
        self.assertTrue(
            self.InstitutionExamTypeSelection.objects.filter(
                institution=self.institution,
                department=department,
                exam_type=exam_type,
            ).exists()
        )
        self.assertFalse(
            self.InstitutionExamTypeSelection.objects.filter(
                institution=self.institution,
                department__isnull=True,
                exam_type=exam_type,
            ).exists()
        )

class InstitutionDepartmentEstablishedDatePermissionTests(APITestCase):
    def setUp(self):
        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(
            name="Established Date Test Region"
        )
        country = country_model.objects.create(
            region=region,
            name="Established Date Test Country",
            code="EDT",
        )
        group = InstitutionTypeGroup.objects.create(
            name="Established Date Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Established Date Test Type",
        )

        self.owner = UserIdentity.objects.create(
            email="established-date-owner@example.com",
            username="established_date_owner",
        )
        self.admin = UserIdentity.objects.create(
            email="established-date-admin@example.com",
            username="established_date_admin",
            is_staff=True,
        )
        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Established Date Test Institution",
            institution_type=institution_type,
            country=country,
        )
        self.department = Department.objects.create(
            name="Established Date Test Department",
            code="EDT-DEPT",
        )
        self.institution.departments.add(self.department)

        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=self.department,
            identity=self.admin,
            is_active=True,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=self.department,
            can_manage_profile=True,
        )
        self.url = reverse(
            "institution-department-profile",
            kwargs={"department_id": self.department.id},
        )

    def test_owner_can_set_and_edit_established_date(self):
        self.client.force_authenticate(user=self.owner)

        first = self.client.put(
            self.url,
            {"established_date": "2001-02-03"},
            format="json",
        )
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["established_date"], "2001-02-03")

        second = self.client.put(
            self.url,
            {"established_date": "2002-03-04"},
            format="json",
        )
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(second.data["established_date"], "2002-03-04")

    def test_department_admin_can_set_date_once_but_cannot_change_or_clear_it(self):
        self.client.force_authenticate(user=self.admin)

        first = self.client.put(
            self.url,
            {"established_date": "2001-02-03"},
            format="json",
        )
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["established_date"], "2001-02-03")

        change = self.client.put(
            self.url,
            {"established_date": "2002-03-04"},
            format="json",
        )
        self.assertEqual(change.status_code, 403, change.data)

        clear = self.client.put(
            self.url,
            {"established_date": ""},
            format="json",
        )
        self.assertEqual(clear.status_code, 403, clear.data)

        profile = InstitutionDepartmentProfile.objects.get(
            institution=self.institution,
            department=self.department,
        )
        self.assertEqual(profile.established_date.isoformat(), "2001-02-03")

class OptionalDepartmentSubjectAPITests(APITestCase):
    def setUp(self):
        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(name="Subject Test Region")
        country = country_model.objects.create(
            region=region,
            name="Subject Test Country",
            code="SUB",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Subject Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Subject Test Institution Type",
        )

        self.owner = UserIdentity.objects.create(
            email="subject-owner@example.com",
            username="subject_owner",
        )
        self.admin = UserIdentity.objects.create(
            email="subject-admin@example.com",
            username="subject_admin",
        )

        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Subject Test Institution",
            institution_type=institution_type,
            country=country,
        )

        self.department = Department.objects.create(
            name="Subject Test Department"
        )
        self.other_department = Department.objects.create(
            name="Subject Other Department"
        )

        self.url = reverse("institution-subjects")
        self.client.force_authenticate(user=self.owner)

    def test_owner_can_create_subject_without_department(self):
        response = self.client.post(
            self.url,
            {"name": "Institution Level Mathematics"},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.data["department_id"])

        subject = Subject.objects.get(id=response.data["id"])
        self.assertIsNone(subject.department_id)

    def test_owner_must_select_department_when_active_departments_exist(self):
        self.institution.departments.add(self.department)

        response = self.client.post(
            self.url,
            {"name": "Department Mathematics"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            Subject.objects.filter(
                name="Department Mathematics"
            ).exists()
        )

    def test_owner_can_create_subject_in_selected_department(self):
        self.institution.departments.add(self.department)

        response = self.client.post(
            self.url,
            {
                "name": "Department Physics",
                "department_id": self.department.id,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.data["department_id"],
            self.department.id,
        )

    def test_department_admin_can_only_use_assigned_department(self):
        self.institution.departments.add(
            self.department,
            self.other_department,
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=self.department,
            identity=self.admin,
            assigned_by=self.owner,
        )
        InstitutionDepartmentSettings.objects.create(
            institution=self.institution,
            department=self.department,
            can_manage_subjects=True,
        )

        central_subject = Subject.objects.create(
            name="Central Subject for Department Admin"
        )
        self.client.force_authenticate(user=self.admin)

        valid_response = self.client.post(
            self.url,
            {
                "central_subject_id": central_subject.id,
                "department_id": self.department.id,
            },
            format="json",
        )

        self.assertEqual(valid_response.status_code, 201)
        self.assertEqual(
            valid_response.data["department_id"],
            self.department.id,
        )

        invalid_response = self.client.post(
            self.url,
            {
                "central_subject_id": central_subject.id,
                "department_id": self.other_department.id,
            },
            format="json",
        )

        self.assertEqual(invalid_response.status_code, 403)


class InstitutionAppearanceTransparencyAPITests(APITestCase):
    def setUp(self):
        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(name="Appearance Test Region")
        country = country_model.objects.create(
            region=region,
            name="Appearance Test Country",
            code="APT",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Appearance Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Appearance Test Type",
        )

        self.owner = UserIdentity.objects.create(
            email="appearance-owner@example.com",
            username="appearance_owner",
        )
        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Appearance Test Institution",
            institution_type=institution_type,
            country=country,
        )

        self.client.force_authenticate(user=self.owner)
        self.url = reverse("institution-appearance-update")

    def test_default_background_image_opacity_is_zero(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["background_image_opacity"], 0)

    @patch("institution.views.get_feature_access", return_value={"access": "free"})
    def test_background_image_opacity_can_be_saved(self, mocked_access):
        response = self.client.put(
            self.url,
            {"background_image_opacity": 63},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["background_image_opacity"], 63)

        self.institution.refresh_from_db()
        self.assertEqual(self.institution.background_image_opacity, 63)

        get_response = self.client.get(self.url)
        self.assertEqual(get_response.data["background_image_opacity"], 63)

    @patch("institution.views.get_feature_access", return_value={"access": "free"})
    def test_out_of_range_background_image_opacity_is_rejected(
        self, mocked_access
    ):
        for value in (-1, 101):
            response = self.client.put(
                self.url,
                {"background_image_opacity": value},
                format="json",
            )
            self.assertEqual(response.status_code, 400)

        self.institution.refresh_from_db()
        self.assertEqual(self.institution.background_image_opacity, 0)

    @patch("institution.views.get_feature_access", return_value={"access": "free"})
    def test_non_integer_background_image_opacity_is_rejected(
        self, mocked_access
    ):
        response = self.client.put(
            self.url,
            {"background_image_opacity": "invalid"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.institution.refresh_from_db()
        self.assertEqual(self.institution.background_image_opacity, 0)


class InstitutionTabBackgroundAPITests(APITestCase):
    def setUp(self):
        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(name="Tab Background Test Region")
        country = country_model.objects.create(
            region=region,
            name="Tab Background Test Country",
            code="TBG",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Tab Background Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Tab Background Test Type",
        )

        self.owner = UserIdentity.objects.create(
            email="tab-background-owner@example.com",
            username="tab_background_owner",
        )
        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Tab Background Test Institution",
            institution_type=institution_type,
            country=country,
        )

        self.client.force_authenticate(user=self.owner)
        self.url = reverse("institution-appearance-update")

    @patch("institution.views.get_feature_access", return_value={"access": "free"})
    def test_tab_background_color_can_be_saved(self, mocked_access):
        response = self.client.put(
            self.url,
            {
                "tab_name": "Overview",
                "tab_background_color": "#123456",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)

        self.institution.refresh_from_db()
        self.assertEqual(
            self.institution.tab_backgrounds["Overview"]["background_color"],
            "#123456",
        )

    @patch("institution.views.get_feature_access", return_value={"access": "free"})
    def test_saving_one_tab_preserves_other_tab_settings(self, mocked_access):
        self.institution.tab_backgrounds = {
            "About": {
                "background_color": "#AABBCC",
                "background_image_opacity": 35,
            }
        }
        self.institution.save(update_fields=["tab_backgrounds"])

        response = self.client.put(
            self.url,
            {
                "tab_name": "Overview",
                "tab_background_color": "#123456",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)

        self.institution.refresh_from_db()
        self.assertEqual(
            self.institution.tab_backgrounds["About"]["background_color"],
            "#AABBCC",
        )
        self.assertEqual(
            self.institution.tab_backgrounds["About"]["background_image_opacity"],
            35,
        )
        self.assertEqual(
            self.institution.tab_backgrounds["Overview"]["background_color"],
            "#123456",
        )

    def test_invalid_tab_name_is_rejected(self):
        response = self.client.put(
            self.url,
            {
                "tab_name": "Unknown Tab",
                "tab_background_color": "#123456",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        self.institution.refresh_from_db()
        self.assertEqual(self.institution.tab_backgrounds, {})

    def test_out_of_range_tab_background_opacity_is_rejected(self):
        for value in (-1, 101):
            response = self.client.put(
                self.url,
                {
                    "tab_name": "Overview",
                    "tab_background_image_opacity": value,
                },
                format="json",
            )
            self.assertEqual(response.status_code, 400)

        self.institution.refresh_from_db()
        self.assertEqual(self.institution.tab_backgrounds, {})

    @patch("institution.views.get_feature_access", return_value={"access": "free"})
    def test_saving_color_removes_previous_tab_image(self, mocked_access):
        self.institution.tab_backgrounds = {
            "Overview": {
                "background_image": "institution_tab_backgrounds/old.png",
                "background_image_opacity": 35,
            }
        }
        self.institution.save(update_fields=["tab_backgrounds"])

        response = self.client.put(
            self.url,
            {
                "tab_name": "Overview",
                "tab_background_color": "#123456",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.institution.refresh_from_db()
        settings = self.institution.tab_backgrounds["Overview"]
        self.assertEqual(settings["background_color"], "#123456")
        self.assertNotIn("background_image", settings)

    @patch("institution.views.get_feature_access", return_value={"access": "free"})
    def test_uploading_image_removes_previous_tab_color(self, mocked_access):
        self.institution.tab_backgrounds = {
            "Overview": {
                "background_color": "#123456",
                "background_image_opacity": 35,
            }
        }
        self.institution.save(update_fields=["tab_backgrounds"])

        image_buffer = BytesIO()
        Image.new("RGB", (100, 100), color="blue").save(image_buffer, format="PNG")
        image_buffer.seek(0)
        uploaded_image = SimpleUploadedFile(
            "tab-background.png",
            image_buffer.read(),
            content_type="image/png",
        )

        response = self.client.put(
            self.url,
            {
                "tab_name": "Overview",
                "tab_background_image": uploaded_image,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.institution.refresh_from_db()
        settings = self.institution.tab_backgrounds["Overview"]
        self.assertTrue(settings.get("background_image"))
        self.assertNotIn("background_color", settings)


class InstitutionAcademicOverviewAttendanceIntegrationTests(APITestCase):
    """Tests for today's Overview statistics and attendance integration."""

    def setUp(self):
        from datetime import date
        from django.apps import apps
        from institution.models import InstitutionAcademicSession

        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(
            name="Overview Integration Test Region"
        )
        country = country_model.objects.create(
            region=region,
            name="Overview Integration Test Country",
            code="OIT",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Overview Integration Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Overview Integration Test Type",
        )

        self.owner = UserIdentity.objects.create(
            email="overview-integration-owner@example.com",
            username="overview_integration_owner",
        )
        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Overview Integration Test Institution",
            institution_type=institution_type,
            country=country,
            global_identity_code="OIT",
        )

        self.session = InstitutionAcademicSession.objects.create(
            institution=self.institution,
            name="Overview Test Session",
            start_date=date(2026, 1, 1),
            end_date=date(2027, 12, 31),
            status="ACTIVE",
            is_current=True,
        )

        self.url = reverse(
            "institution-academic-overview",
            kwargs={"username": self.owner.username},
        )

    def get_overview(self):
        return self.client.get(self.url)

    def test_student_integration_uses_today_attendance_records(self):
        from django.utils import timezone
        from institution.models import (
            InstitutionAttendanceSettings,
            Student,
            StudentEnrollment,
            StudentAttendance,
        )

        today = timezone.localdate()

        InstitutionAttendanceSettings.objects.create(
            institution=self.institution,
            student_attendance_enabled=True,
        )

        male_student = Student.objects.create(
            global_student_id="OIT-ST-001",
            name="Overview Male Student",
            gender="Male",
        )
        female_student = Student.objects.create(
            global_student_id="OIT-ST-002",
            name="Overview Female Student",
            gender="Female",
        )

        male_enrollment = StudentEnrollment.objects.create(
            student=male_student,
            institution=self.institution,
            academic_session=self.session,
            class_name="Class 6",
        )
        female_enrollment = StudentEnrollment.objects.create(
            student=female_student,
            institution=self.institution,
            academic_session=self.session,
            class_name="Class 6",
        )

        StudentAttendance.objects.create(
            enrollment=male_enrollment,
            date=today,
            status=StudentAttendance.STATUS_PRESENT,
        )
        StudentAttendance.objects.create(
            enrollment=female_enrollment,
            date=today,
            status=StudentAttendance.STATUS_LEAVE,
        )

        response = self.get_overview()

        self.assertEqual(response.status_code, 200)
        students = response.data["students"]
        self.assertEqual(students["date"], today.isoformat())
        self.assertEqual(students["total"], 2)
        self.assertEqual(students["male"], 1)
        self.assertEqual(students["female"], 1)
        self.assertEqual(students["present"], 1)
        self.assertEqual(students["leave"], 1)
        self.assertEqual(students["absent"], 0)

    def test_student_integration_without_today_records_counts_all_absent(self):
        from django.utils import timezone
        from institution.models import (
            InstitutionAttendanceSettings,
            Student,
            StudentEnrollment,
        )

        today = timezone.localdate()

        InstitutionAttendanceSettings.objects.create(
            institution=self.institution,
            student_attendance_enabled=True,
        )

        student = Student.objects.create(
            global_student_id="OIT-ST-003",
            name="No Attendance Student",
            gender="Male",
        )
        StudentEnrollment.objects.create(
            student=student,
            institution=self.institution,
            academic_session=self.session,
            class_name="Class 6",
        )

        response = self.get_overview()

        self.assertEqual(response.status_code, 200)
        students = response.data["students"]
        self.assertEqual(students["date"], today.isoformat())
        self.assertEqual(students["total"], 1)
        self.assertEqual(students["present"], 0)
        self.assertEqual(students["leave"], 0)
        self.assertEqual(students["absent"], 1)

    def test_staff_integration_separates_teachers_and_staff(self):
        from django.utils import timezone
        from institution.models import (
            InstitutionAttendanceSettings,
            InstitutionStaffService,
            InstitutionStaffAttendance,
            UnclaimedPerson,
        )

        today = timezone.localdate()

        InstitutionAttendanceSettings.objects.create(
            institution=self.institution,
            staff_attendance_enabled=True,
        )

        teacher_identity = UserIdentity.objects.create(
            email="overview-teacher@example.com",
            username="overview_teacher",
        )
        teacher_service = InstitutionStaffService.objects.create(
            institution=self.institution,
            identity=teacher_identity,
            person_type="TEACHER",
            designation="Teacher",
            joining_date=today,
        )

        manual_teacher = UnclaimedPerson.objects.create(
            institution=self.institution,
            full_name="Manual Overview Teacher",
            person_type="TEACHER",
            designation="Teacher",
            joining_date=today,
        )

        staff_identity = UserIdentity.objects.create(
            email="overview-staff@example.com",
            username="overview_staff",
        )
        InstitutionStaffService.objects.create(
            institution=self.institution,
            identity=staff_identity,
            person_type="STAFF",
            designation="Staff",
            joining_date=today,
        )

        InstitutionStaffAttendance.objects.create(
            staff_service=teacher_service,
            date=today,
            status=InstitutionStaffAttendance.STATUS_PRESENT,
        )
        InstitutionStaffAttendance.objects.create(
            unclaimed_person=manual_teacher,
            date=today,
            status=InstitutionStaffAttendance.STATUS_LEAVE,
        )

        response = self.get_overview()

        self.assertEqual(response.status_code, 200)

        teachers = response.data["teachers"]
        self.assertEqual(teachers["date"], today.isoformat())
        self.assertEqual(teachers["total"], 2)
        self.assertEqual(teachers["present"], 1)
        self.assertEqual(teachers["leave"], 1)
        self.assertEqual(teachers["absent"], 0)

        staff = response.data["staff"]
        self.assertEqual(staff["date"], today.isoformat())
        self.assertEqual(staff["total"], 1)
        self.assertEqual(staff["present"], 0)
        self.assertEqual(staff["leave"], 0)
        self.assertEqual(staff["absent"], 1)

    def test_integration_off_uses_only_today_manual_academic_data(self):
        from datetime import timedelta
        from django.utils import timezone
        from institution.models import InstitutionAcademicData

        today = timezone.localdate()
        yesterday = today - timedelta(days=1)

        for category, total in (
            ("Students", 25),
            ("Teachers", 5),
            ("Staff", 8),
        ):
            InstitutionAcademicData.objects.create(
                institution=self.institution,
                date=yesterday,
                category=category,
                total=total + 100,
                present=total + 100,
            )
            InstitutionAcademicData.objects.create(
                institution=self.institution,
                date=today,
                category=category,
                total=total,
                present=total - 1,
                leave=1,
            )

        response = self.get_overview()

        self.assertEqual(response.status_code, 200)

        for key, total in (
            ("students", 25),
            ("teachers", 5),
            ("staff", 8),
        ):
            metrics = response.data[key]
            self.assertEqual(metrics["date"], today.isoformat())
            self.assertEqual(metrics["total"], total)
            self.assertEqual(metrics["present"], total - 1)
            self.assertEqual(metrics["leave"], 1)

    def test_missing_attendance_settings_does_not_create_settings(self):
        from institution.models import InstitutionAttendanceSettings

        self.assertFalse(
            InstitutionAttendanceSettings.objects.filter(
                institution=self.institution
            ).exists()
        )

        response = self.get_overview()

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            InstitutionAttendanceSettings.objects.filter(
                institution=self.institution
            ).exists()
        )

class InstitutionAttendanceDetailsVisibilityTests(APITestCase):
    def setUp(self):
        country_model = apps.get_model("organization", "Country")
        region_model = country_model._meta.get_field(
            "region"
        ).remote_field.model

        region = region_model.objects.create(
            name="Attendance Details Test Region"
        )
        country = country_model.objects.create(
            region=region,
            name="Attendance Details Test Country",
            code="ADT",
        )

        group = InstitutionTypeGroup.objects.create(
            name="Attendance Details Test Group"
        )
        institution_type = InstitutionType.objects.create(
            group=group,
            name="Attendance Details Test Type",
        )

        self.owner = UserIdentity.objects.create(
            email="details-owner@example.com",
            username="details_owner",
        )
        self.admin = UserIdentity.objects.create(
            email="details-admin@example.com",
            username="details_admin",
        )
        self.other = UserIdentity.objects.create(
            email="details-other@example.com",
            username="details_other",
        )

        self.institution = InstitutionProfile.objects.create(
            identity=self.owner,
            institution_name="Attendance Details Institution",
            institution_type=institution_type,
            country=country,
        )

        self.department = Department.objects.create(
            name="Attendance Details Department"
        )
        InstitutionDepartmentAdmin.objects.create(
            institution=self.institution,
            department=self.department,
            identity=self.admin,
            assigned_by=self.owner,
            is_active=True,
        )

        self.settings = InstitutionAttendanceSettings.objects.create(
            institution=self.institution,
            attendance_details_visibility="PUBLIC",
            student_attendance_enabled=False,
            staff_attendance_enabled=False,
        )

        self.url = reverse(
            "institution-attendance-details-public",
            kwargs={"username": self.owner.username},
        )

    def test_public_visibility_allows_anonymous_request(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(
            self.url,
            {"category": "students", "status": "P"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["available"])
        self.assertEqual(response.data["results"], [])

    def test_owner_only_blocks_anonymous_and_allows_owner(self):
        self.settings.attendance_details_visibility = "OWNER_ONLY"
        self.settings.save(update_fields=["attendance_details_visibility"])

        self.client.force_authenticate(user=None)
        denied = self.client.get(
            self.url,
            {"category": "students", "status": "P"},
        )
        self.assertEqual(denied.status_code, 403)

        self.client.force_authenticate(user=self.owner)
        allowed = self.client.get(
            self.url,
            {"category": "students", "status": "P"},
        )
        self.assertEqual(allowed.status_code, 200)

    def test_admin_only_allows_active_department_admin(self):
        self.settings.attendance_details_visibility = "ADMIN_ONLY"
        self.settings.save(update_fields=["attendance_details_visibility"])

        self.client.force_authenticate(user=self.admin)
        allowed = self.client.get(
            self.url,
            {"category": "students", "status": "P"},
        )
        self.assertEqual(allowed.status_code, 200)

        self.client.force_authenticate(user=self.other)
        denied = self.client.get(
            self.url,
            {"category": "students", "status": "P"},
        )
        self.assertEqual(denied.status_code, 403)

    def test_staff_integration_off_returns_no_person_details(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(
            self.url,
            {"category": "teachers", "status": "P"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["available"])
        self.assertEqual(response.data["count"], 0)
        self.assertEqual(response.data["results"], [])

    def test_invalid_category_and_status_are_rejected(self):
        invalid_category = self.client.get(
            self.url,
            {"category": "parents", "status": "P"},
        )
        self.assertEqual(invalid_category.status_code, 400)

        invalid_status = self.client.get(
            self.url,
            {"category": "students", "status": "X"},
        )
        self.assertEqual(invalid_status.status_code, 400)
