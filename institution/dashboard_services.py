import calendar
from datetime import timedelta
from django.db.models import Q, Count
from django.db.models.functions import TruncDate, TruncMonth
from django.contrib.contenttypes.models import ContentType

from activity.models import Activity, ActivityLike, ActivityComment
from activity.dashboard_services import get_account_engagement_summary
from django.utils import timezone

from .models import (
    InstitutionProfile,
    InstitutionDepartmentAdmin,
    InstitutionDepartmentSettings,
    InstitutionAcademicSession,
    InstitutionAttendanceSettings,
    InstitutionHoliday,
    StudentEnrollment,
    StudentAttendance,
    StudentAttendanceSnapshot,
    InstitutionStaffService,
    InstitutionStaffAttendance,
    UnclaimedPerson,
)


PERMISSION_FIELDS = (
    "can_manage_students",
    "can_manage_subjects",
    "can_manage_attendance",
    "can_manage_marks",
    "can_manage_results",
    "can_publish_results",
    "can_manage_profile",
    "can_manage_teachers_staff",
    "can_manage_grade",
    "can_manage_exam_types",
    "can_manage_exams",
    "can_manage_academic_periods",
)


def _permissions(institution, department=None, is_owner=False):
    if is_owner:
        return {field: True for field in PERMISSION_FIELDS}

    settings_obj = InstitutionDepartmentSettings.objects.filter(
        institution=institution,
        department=department,
    ).first()

    return {
        field: bool(getattr(settings_obj, field, False))
        for field in PERMISSION_FIELDS
    }


def _today_attendance(total, saved_statuses, is_holiday):
    if is_holiday:
        return {"present": 0, "absent": 0, "leave": 0, "holiday": True}

    absent = saved_statuses.count("A")
    leave = saved_statuses.count("L")
    present = max(total - absent - leave, 0)

    return {
        "present": present,
        "absent": absent,
        "leave": leave,
        "holiday": False,
    }




def _engagement_period_start(period, now):
    if period == "all":
        return None

    if period in {"7d", "30d", "90d"}:
        days = {"7d": 7, "30d": 30, "90d": 90}[period]
        return now - timedelta(days=days)

    months = {"6m": 6, "1y": 12}[period]
    month_index = now.month - 1 - months
    year = now.year + month_index // 12
    month = month_index % 12 + 1
    day = min(now.day, calendar.monthrange(year, month)[1])

    return now.replace(year=year, month=month, day=day)


def _engagement_summary(institution, period="all"):
    """Use the central engagement engine for institution dashboard data."""
    return get_account_engagement_summary(institution, period)


def _scope_summary(institution, department, is_owner, period="all"):
    today = timezone.localdate()
    permissions = _permissions(institution, department, is_owner)

    sessions = InstitutionAcademicSession.objects.filter(
        institution=institution,
        is_active=True,
        is_current=True,
    ).order_by("id")

    session_count = sessions.count()
    session = sessions.first() if session_count == 1 else None

    if session_count == 0:
        session_status = "NOT_SET"
    elif session_count > 1:
        session_status = "MULTIPLE_CURRENT_SESSIONS"
    else:
        session_status = "SET"

    department_filter = {}
    if department is not None:
        department_filter["department"] = department

    student_total = None
    student_attendance = None

    attendance_settings = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    student_integration_enabled = bool(
        attendance_settings
        and attendance_settings.student_attendance_enabled
    )

    running_enrollments = StudentEnrollment.objects.filter(
        institution=institution,
        status=StudentEnrollment.STATUS_RUNNING,
        **department_filter,
    )

    student_snapshot = None
    if not student_integration_enabled and department is None:
        student_snapshot = StudentAttendanceSnapshot.objects.filter(
            institution=institution, date=today
        ).first()

    if permissions["can_manage_students"]:
        if student_integration_enabled:
            student_total = running_enrollments.count()
        elif student_snapshot is not None:
            student_total = student_snapshot.total
        elif session is not None:
            student_total = StudentEnrollment.objects.filter(
                institution=institution,
                academic_session=session,
                status=StudentEnrollment.STATUS_RUNNING,
                **department_filter,
            ).count()

    if permissions["can_manage_attendance"]:
        if student_integration_enabled:
            weekly_holidays = (
                attendance_settings.weekly_holidays
                if isinstance(attendance_settings.weekly_holidays, list)
                else []
            )

            is_student_holiday = today.weekday() in weekly_holidays

            student_statuses = list(
                StudentAttendance.objects.filter(
                    enrollment__in=running_enrollments,
                    date=today,
                    status__in=["P", "A", "L"],
                ).values_list("status", flat=True)
            )

            student_attendance = {
                "present": student_statuses.count("P"),
                "absent": student_statuses.count("A"),
                "leave": student_statuses.count("L"),
                "holiday": is_student_holiday,
            }

        elif student_snapshot is not None:
            student_attendance = {
                "present": student_snapshot.present,
                "absent": student_snapshot.absent,
                "leave": student_snapshot.leave,
                "holiday": False,
            }
        elif session is not None:
            attendance_enrollments = StudentEnrollment.objects.filter(
                institution=institution,
                academic_session=session,
                **department_filter,
            )

            attendance_total = attendance_enrollments.count()

            weekly_holidays = (
                attendance_settings.weekly_holidays
                if attendance_settings
                and isinstance(attendance_settings.weekly_holidays, list)
                else []
            )

            student_holiday = InstitutionHoliday.objects.filter(
                institution=institution,
                academic_session=session,
                from_date__lte=today,
                to_date__gte=today,
                is_active=True,
            ).exists()

            is_student_holiday = (
                student_holiday or today.weekday() in weekly_holidays
            )

            student_statuses = list(
                StudentAttendance.objects.filter(
                    enrollment__in=attendance_enrollments,
                    date=today,
                ).values_list("status", flat=True)
            )

            student_attendance = _today_attendance(
                attendance_total,
                student_statuses,
                is_student_holiday,
            )

    staff_total = None
    staff_attendance = None

    if (
        permissions["can_manage_teachers_staff"]
        or permissions["can_manage_attendance"]
    ):
        staff_services = InstitutionStaffService.objects.filter(
            institution=institution,
            status=InstitutionStaffService.STATUS_RUNNING,
            is_active=True,
        )

        manual_staff = UnclaimedPerson.objects.filter(
            institution=institution,
            status=UnclaimedPerson.STATUS_RUNNING,
            is_active=True,
        )

        if department is not None:
            staff_services = staff_services.filter(
                department=department.name,
            )
            manual_staff = manual_staff.filter(
                department=department.name,
            )

        staff_total_count = staff_services.count() + manual_staff.count()

        if permissions["can_manage_teachers_staff"]:
            staff_total = staff_total_count

        if permissions["can_manage_attendance"]:
            attendance_settings = InstitutionAttendanceSettings.objects.filter(
                institution=institution,
            ).first()

            weekly_holidays = (
                attendance_settings.weekly_holidays
                if attendance_settings
                and isinstance(attendance_settings.weekly_holidays, list)
                else []
            )

            staff_holiday = InstitutionHoliday.objects.filter(
                institution=institution,
                from_date__lte=today,
                to_date__gte=today,
                is_active=True,
            ).exists()

            is_staff_holiday = (
                staff_holiday or today.weekday() in weekly_holidays
            )

            if is_staff_holiday:
                staff_statuses = []
            else:
                staff_records = InstitutionStaffAttendance.objects.filter(
                    date=today,
                ).filter(
                    Q(staff_service__in=staff_services)
                    | Q(unclaimed_person__in=manual_staff)
                )

                staff_statuses = list(
                    staff_records.values_list("status", flat=True)
                )

            staff_attendance = _today_attendance(
                staff_total_count,
                staff_statuses,
                is_staff_holiday,
            )

    departments = []
    if is_owner:
        departments = list(
            institution.departments.filter(is_active=True)
            .order_by("name")
            .values("id", "name", "code")
        )

    return {
        "institution": {
            "id": institution.id,
            "name": institution.institution_name,
            "username": institution.identity.username,
            "type": institution.institution_type.name,
        },
        "scope": {
            "type": "INSTITUTION" if is_owner else "DEPARTMENT",
            "department": (
                {
                    "id": department.id,
                    "name": department.name,
                    "code": department.code,
                }
                if department is not None else None
            ),
        },
        "academic_session": {
            "status": session_status,
            "id": session.id if session else None,
            "name": session.name if session else None,
        },
        "counts": {
            "students": student_total,
            "teachers_staff": staff_total,
        },
        "attendance_today": {
            "students": student_attendance,
            "teachers_staff": staff_attendance,
        },
        "permissions": permissions,
        "departments": departments,
        "engagement": _engagement_summary(institution, period) if is_owner else None,
        "generated_at": timezone.now().isoformat(),
    }


def get_dashboard_summary(identity, period="all"):
    owner_institution = InstitutionProfile.objects.filter(
        identity=identity,
        is_active=True,
    ).first()

    if owner_institution is not None:
        return {
            "role": "OWNER",
            "dashboards": [
                _scope_summary(owner_institution, None, True, period)
            ],
        }

    assignments = (
        InstitutionDepartmentAdmin.objects.filter(
            identity=identity,
            is_active=True,
            institution__is_active=True,
            department__is_active=True,
            institution__departments__is_active=True,
        )
        .select_related("institution", "department")
        .order_by("institution__institution_name", "department__name", "id")
    )

    dashboards = []
    seen = set()

    for assignment in assignments:
        institution = assignment.institution
        department = assignment.department

        if not institution.departments.filter(
            id=department.id,
            is_active=True,
        ).exists():
            continue

        key = (institution.id, department.id)
        if key in seen:
            continue
        seen.add(key)

        dashboards.append(
            _scope_summary(institution, department, False, period)
        )

    return {
        "role": "DEPARTMENT_ADMIN",
        "dashboards": dashboards,
    }
