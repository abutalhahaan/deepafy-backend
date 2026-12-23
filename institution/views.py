from institution.models import Department
from core.services.image_processor import process_image

from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication
from urllib.parse import urlparse, parse_qs
from django.db import IntegrityError, transaction
from django.db.models import Q
import re
import json
from django.core.files.storage import default_storage
from django.utils import timezone
from django.core.mail import send_mail

from core.services.feature_access import get_feature_access
from institution.services import generate_global_student_id
from core.views import IsDeepafyAdmin
from .models import (
    InstitutionTypeGroup,
    InstitutionProfile,
    InstitutionDepartmentAdmin,
    InstitutionDepartmentSettings,
    InstitutionDepartmentProfile,
    InstitutionDepartmentHistory,
    InstitutionDepartmentFacilityCategory,
    InstitutionDepartmentFacility,
    InstitutionDepartmentFacilityPhoto,
    InstitutionDepartmentFacilityLike,
    InstitutionDepartmentFacilityShare,
    InstitutionDepartmentFacilityComment,

    InstitutionAuthority,
    InstitutionAcademicData,
    InstitutionAcademicLevel,
    InstitutionAdmissionType,
    InstitutionAcademicSession,
    InstitutionResultPeriodSettings,
    InstitutionStaffService,
    InstitutionStaffAttendance,
    UnclaimedPerson,
    UnclaimedPersonQualification,
    Subject,
    Student,
    StudentEnrollment,
    StudentEnrollmentAcademicValue,
    StudentInstitutionIdentity,
    StudentProfilePhoto,
    InstitutionAttendanceSettings,
    InstitutionHoliday,
    StudentAttendance,
    InstitutionClassSubject,
    StudentSubject,
    CentralExamType,
    InstitutionExamTypeSelection,
    InstitutionExam,
    InstitutionExamSubject,
    InstitutionExamMark,
    InstitutionGradeScale,
    InstitutionGradeRange,
    InstitutionGradeScaleVersion,
)
from identity.models import UserIdentity, AcademicBackground



def get_institution_department_access(request):
    """
    Return (institution, department, is_owner).
    Owners have full institution access; department admins are limited
    to one active department assignment.
    """
    institution = InstitutionProfile.objects.filter(
        identity=request.user,
        is_active=True,
    ).first()

    if institution is not None:
        return institution, None, True

    assignment = (
        InstitutionDepartmentAdmin.objects
        .filter(
            identity=request.user,
            is_active=True,
            institution__is_active=True,
            department__is_active=True,
        )
        .select_related("institution", "department")
        .order_by("id")
        .first()
    )

    if assignment is None:
        return None, None, False

    if not assignment.institution.departments.filter(
        id=assignment.department_id,
        is_active=True,
    ).exists():
        return None, None, False

    return assignment.institution, assignment.department, False


def has_department_staff_management_permission(
    institution,
    identity,
    department_name,
):
    department_name = str(department_name or "").strip()
    if not department_name:
        return False

    assignments = (
        InstitutionDepartmentAdmin.objects
        .filter(
            identity=identity,
            institution=institution,
            is_active=True,
            department__is_active=True,
            department__name=department_name,
        )
        .select_related("department")
    )

    for assignment in assignments:
        if not institution.departments.filter(
            id=assignment.department_id,
            is_active=True,
        ).exists():
            continue

        if InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assignment.department,
            can_manage_teachers_staff=True,
        ).exists():
            return True

    return False


def sync_staff_retirement_status(institution):
    """
    Automatically move staff whose retirement date has arrived
    from RUNNING to RETIRED.

    Applies to both:
    - Deepafy staff (InstitutionStaffService)
    - Manual staff (UnclaimedPerson)

    Records are preserved and remain active so they can appear
    in the existing Retired Alumni section.
    """

    today = timezone.localdate()

    InstitutionStaffService.objects.filter(
        institution=institution,
        is_active=True,
        status=InstitutionStaffService.STATUS_RUNNING,
        retirement_date__isnull=False,
        retirement_date__lte=today,
    ).update(
        status=InstitutionStaffService.STATUS_RETIRED,
    )

    UnclaimedPerson.objects.filter(
        institution=institution,
        is_active=True,
        status=UnclaimedPerson.STATUS_RUNNING,
        retirement_date__isnull=False,
        retirement_date__lte=today,
    ).update(
        status=UnclaimedPerson.STATUS_RETIRED,
    )



@api_view(["GET", "PUT"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_result_period_settings(request):
    """Read or save institution-wide or department-specific result periods."""
    institution, department, is_owner = get_institution_department_access(request)

    if institution is None:
        return Response(
            {"detail": "Institution access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        department_settings = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=department,
        ).first()

        if request.method == "PUT" and not (
            department_settings and department_settings.can_manage_academic_periods
        ):
            return Response(
                {"detail": "You do not have permission to manage academic periods."},
                status=status.HTTP_403_FORBIDDEN,
            )

    settings_filter = {
        "institution": institution,
        "department": department,
    }

    if request.method == "GET":
        settings_obj = InstitutionResultPeriodSettings.objects.filter(
            **settings_filter
        ).first()

        return Response({
            "years": settings_obj.years if settings_obj else [],
            "semesters": settings_obj.semesters if settings_obj else [],
        })

    data = request.data
    years = data.get("years")
    semesters = data.get("semesters")

    if not isinstance(years, list) or not isinstance(semesters, list):
        return Response(
            {"detail": "Years and semesters must both be lists."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    allowed_years = [
        f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'} Year"
        for n in range(1, 5)
    ]
    allowed_semesters = [
        f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'} Semester"
        for n in range(1, 21)
    ]

    if (
        any(not isinstance(v, str) or v not in allowed_years for v in years)
        or any(
            not isinstance(v, str) or v not in allowed_semesters
            for v in semesters
        )
    ):
        return Response(
            {"detail": "One or more Year or Semester options are invalid."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    settings_obj, _ = InstitutionResultPeriodSettings.objects.get_or_create(
        **settings_filter,
    )
    settings_obj.years = [v for v in allowed_years if v in years]
    settings_obj.semesters = [v for v in allowed_semesters if v in semesters]
    settings_obj.save(update_fields=["years", "semesters", "updated_at"])

    return Response({
        "years": settings_obj.years,
        "semesters": settings_obj.semesters,
    })

@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_academic_sessions(request):
    """
    List or create academic sessions for the authenticated institution.
    """

    profile, department, is_owner = get_institution_department_access(request)
    if profile is None:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method != "GET" and not is_owner:
        return Response(
            {"detail": "Only the institution owner can manage academic sessions."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if request.method == "GET":
        sessions = InstitutionAcademicSession.objects.filter(
            institution=profile,
            is_active=True,
        )

        return Response({
            "count": sessions.count(),
            "results": [
                {
                    "id": session.id,
                    "name": session.name,
                    "start_date": session.start_date.isoformat(),
                    "end_date": session.end_date.isoformat(),
                    "status": session.status,
                    "is_current": session.is_current,
                    "is_active": session.is_active,
                }
                for session in sessions
            ],
        })

    data = request.data

    name = str(data.get("name") or "").strip()
    start_date = data.get("start_date")
    end_date = data.get("end_date")
    session_status = str(
        data.get("status")
        or InstitutionAcademicSession.STATUS_UPCOMING
    ).strip().upper()

    if not name:
        return Response(
            {"detail": "Session name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not start_date or not end_date:
        return Response(
            {"detail": "Start date and end date are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    valid_statuses = {
        choice[0]
        for choice in InstitutionAcademicSession.STATUS_CHOICES
    }

    if session_status not in valid_statuses:
        return Response(
            {"detail": "Invalid session status."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if InstitutionAcademicSession.objects.filter(
        institution=profile,
        name=name,
    ).exists():
        return Response(
            {"detail": "This session already exists for this institution."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        from datetime import date, timedelta, timedelta

        parsed_start = date.fromisoformat(str(start_date))
        parsed_end = date.fromisoformat(str(end_date))
    except ValueError:
        return Response(
            {"detail": "Invalid date format. Use YYYY-MM-DD."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if parsed_end < parsed_start:
        return Response(
            {"detail": "End date cannot be before start date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    is_current = bool(data.get("is_current", False))

    if is_current:
        InstitutionAcademicSession.objects.filter(
            institution=profile,
            is_current=True,
        ).update(is_current=False)

    session = InstitutionAcademicSession.objects.create(
        institution=profile,
        name=name,
        start_date=parsed_start,
        end_date=parsed_end,
        status=session_status,
        is_current=is_current,
    )

    return Response(
        {
            "id": session.id,
            "name": session.name,
            "start_date": session.start_date.isoformat(),
            "end_date": session.end_date.isoformat(),
            "status": session.status,
            "is_current": session.is_current,
            "is_active": session.is_active,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_academic_session_detail(request, session_id):
    """
    Update an academic session owned by the authenticated institution.
    """

    try:
        profile = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        session = InstitutionAcademicSession.objects.get(
            id=session_id,
            institution=profile,
            is_active=True,
        )
    except InstitutionAcademicSession.DoesNotExist:
        return Response(
            {"detail": "Academic session not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    data = request.data

    # Archived sessions are historical records and are locked.
    if session.status == InstitutionAcademicSession.STATUS_ARCHIVED:
        return Response(
            {"detail": "Archived sessions cannot be edited."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Closed sessions keep their historical identity.
    if session.status == InstitutionAcademicSession.STATUS_CLOSED:
        if "name" in data:
            return Response(
                {"detail": "Closed session name cannot be changed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    name = str(data.get("name", session.name)).strip()
    start_date = data.get(
        "start_date",
        session.start_date.isoformat(),
    )
    end_date = data.get(
        "end_date",
        session.end_date.isoformat(),
    )
    session_status = str(
        data.get("status", session.status)
    ).strip().upper()

    if not name:
        return Response(
            {"detail": "Session name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    valid_statuses = {
        choice[0]
        for choice in InstitutionAcademicSession.STATUS_CHOICES
    }

    if session_status not in valid_statuses:
        return Response(
            {"detail": "Invalid session status."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if InstitutionAcademicSession.objects.filter(
        institution=profile,
        name=name,
    ).exclude(id=session.id).exists():
        return Response(
            {"detail": "This session already exists for this institution."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        from datetime import date, timedelta

        parsed_start = date.fromisoformat(str(start_date))
        parsed_end = date.fromisoformat(str(end_date))
    except ValueError:
        return Response(
            {"detail": "Invalid date format. Use YYYY-MM-DD."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if parsed_end < parsed_start:
        return Response(
            {"detail": "End date cannot be before start date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    is_current = bool(
        data.get("is_current", session.is_current)
    )

    if is_current:
        InstitutionAcademicSession.objects.filter(
            institution=profile,
            is_current=True,
        ).exclude(id=session.id).update(
            is_current=False
        )

    session.name = name
    session.start_date = parsed_start
    session.end_date = parsed_end
    session.status = session_status
    session.is_current = is_current
    session.save(
        update_fields=[
            "name",
            "start_date",
            "end_date",
            "status",
            "is_current",
            "updated_at",
        ]
    )

    return Response({
        "id": session.id,
        "name": session.name,
        "start_date": session.start_date.isoformat(),
        "end_date": session.end_date.isoformat(),
        "status": session.status,
        "is_current": session.is_current,
        "is_active": session.is_active,
    })



@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_my_department_access(request):
    """List the current user's assignments or verify password for one department."""
    assignments = (
        InstitutionDepartmentAdmin.objects
        .filter(
            identity=request.user,
            is_active=True,
            institution__is_active=True,
            department__is_active=True,
        )
        .select_related("institution", "department")
        .order_by("institution__institution_name", "department__name")
    )

    assignments = [
        item for item in assignments
        if item.institution.departments.filter(
            id=item.department_id,
            is_active=True,
        ).exists()
    ]


    if request.method == "GET":
        return Response({
            "results": [
                {
                    "institution_username": item.institution.identity.username,
                    "institution_name": item.institution.institution_name,
                    "department_id": item.department_id,
                    "department_name": item.department.name,
                }
                for item in assignments
            ]
        })

    password = request.data.get("password")
    department_id = request.data.get("department_id")

    if not isinstance(password, str) or not password:
        return Response(
            {"detail": "Password is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        department_id = int(department_id)
    except (TypeError, ValueError):
        return Response(
            {"detail": "A valid department_id is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not request.user.check_password(password):
        return Response(
            {"detail": "Invalid password."},
            status=status.HTTP_403_FORBIDDEN,
        )

    assignment = next(
        (item for item in assignments if item.department_id == department_id),
        None,
    )

    if assignment is None:
        return Response(
            {"detail": "You are not an active admin for this department."},
            status=status.HTTP_403_FORBIDDEN,
        )

    settings_obj = InstitutionDepartmentSettings.objects.filter(
        institution=assignment.institution,
        department=assignment.department,
    ).first()

    return Response({
        "verified": True,
        "institution_username": assignment.institution.identity.username,
        "institution_name": assignment.institution.institution_name,
        "department_id": assignment.department_id,
        "department_name": assignment.department.name,
        "permissions": {
            "can_manage_students": settings_obj.can_manage_students if settings_obj else False,
            "can_manage_subjects": settings_obj.can_manage_subjects if settings_obj else False,
            "can_manage_attendance": settings_obj.can_manage_attendance if settings_obj else False,
            "can_manage_marks": settings_obj.can_manage_marks if settings_obj else False,
            "can_manage_results": settings_obj.can_manage_results if settings_obj else False,
            "can_publish_results": settings_obj.can_publish_results if settings_obj else False,
        },
    })


@api_view(["GET", "POST", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_department_admins(request):
    """Manage department-admin assignments for the authenticated institution owner."""
    try:
        institution = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Only an institution owner can manage department admins."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if request.method == "GET":
        assignments = (
            InstitutionDepartmentAdmin.objects
            .filter(institution=institution, is_active=True)
            .select_related("department", "identity")
            .order_by("department__name", "identity__username")
        )
        return Response({
            "results": [
                {
                    "id": item.id,
                    "department_id": item.department_id,
                    "department_name": item.department.name,
                    "username": item.identity.username,
                    "first_name": item.identity.first_name,
                    "last_name": item.identity.last_name,
                    "email": item.identity.email,
                    "is_active": item.is_active,
                }
                for item in assignments
            ],
        })

    if request.method == "POST":
        username = str(request.data.get("username") or "").strip()
        try:
            department_id = int(request.data.get("department_id"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "A valid department_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not username:
            return Response(
                {"detail": "An existing Deepafy username is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        department = institution.departments.filter(
            id=department_id,
            is_active=True,
        ).first()
        if department is None:
            return Response(
                {"detail": "Select a department belonging to this institution."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        identity = UserIdentity.objects.filter(
            username__iexact=username,
            is_active=True,
        ).exclude(
            status__in=[
                UserIdentity.Status.INACTIVE,
                UserIdentity.Status.SUSPENDED,
                UserIdentity.Status.RESTRICTED,
                UserIdentity.Status.LOCKED,
                UserIdentity.Status.DEACTIVATED,
                UserIdentity.Status.DELETED,
            ],
        ).first()
        if identity is None:
            return Response(
                {"detail": "No active Deepafy account found for this username."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if identity.pk == request.user.pk:
            return Response(
                {"detail": "The institution owner cannot be assigned as a department admin."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        assignment, created = InstitutionDepartmentAdmin.objects.get_or_create(
            institution=institution,
            department=department,
            identity=identity,
            defaults={"assigned_by": request.user, "is_active": True},
        )
        if not created:
            if assignment.is_active:
                return Response(
                    {"detail": "This user is already an admin for this department."},
                    status=status.HTTP_409_CONFLICT,
                )
            assignment.is_active = True
            assignment.assigned_by = request.user
            assignment.save(update_fields=[
                "is_active", "assigned_by", "updated_at",
            ])

        return Response({
            "id": assignment.id,
            "department_id": department.id,
            "department_name": department.name,
            "username": identity.username,
            "is_active": assignment.is_active,
        }, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    try:
        assignment_id = int(request.data.get("assignment_id"))
    except (TypeError, ValueError):
        return Response(
            {"detail": "A valid assignment_id is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    assignment = InstitutionDepartmentAdmin.objects.filter(
        id=assignment_id,
        institution=institution,
        is_active=True,
    ).first()
    if assignment is None:
        return Response(
            {"detail": "Active department-admin assignment not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    assignment.is_active = False
    assignment.save(update_fields=["is_active", "updated_at"])
    return Response({"detail": "Department admin access revoked."})


@api_view(["GET", "PUT"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_selected_departments(request):
    """List or save the authenticated institution's selected global departments."""
    profile = InstitutionProfile.objects.filter(
        identity=request.user,
        is_active=True,
    ).first()

    if profile:
        if request.method == "PUT":
            department_ids = request.data.get("department_ids")
            if not isinstance(department_ids, list):
                return Response(
                    {"detail": "department_ids must be a list."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                department_ids = list({int(value) for value in department_ids})
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Every department ID must be an integer."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            departments = Department.objects.filter(
                id__in=department_ids,
                is_active=True,
            )
            if departments.count() != len(department_ids):
                return Response(
                    {"detail": "One or more departments do not exist or are inactive."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            profile.departments.set(departments)

        selected = profile.departments.filter(is_active=True).order_by("name")
    else:
        if request.method == "PUT":
            return Response(
                {"detail": "Department admins cannot change selected departments."},
                status=status.HTTP_403_FORBIDDEN,
            )

        assignments = InstitutionDepartmentAdmin.objects.filter(
            identity=request.user,
            is_active=True,
            institution__is_active=True,
            department__is_active=True,
        ).select_related("institution", "department")

        selected_ids = [
            item.department_id
            for item in assignments
            if item.institution.departments.filter(
                id=item.department_id,
                is_active=True,
            ).exists()
        ]
        selected = Department.objects.filter(
            id__in=selected_ids,
            is_active=True,
        ).order_by("name")

    return Response({
        "results": [
            {
                "id": department.id,
                "name": department.name,
                "code": department.code,
            }
            for department in selected
        ],
    })



@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([AllowAny])
def institution_departments(request):
    """
    List active global departments or create a department.

    Department creation is restricted to Deepafy Admin.
    """

    if request.method == "GET":
        query = str(request.query_params.get("q") or "").strip()

        departments = Department.objects.filter(is_active=True)

        if query:
            departments = departments.filter(name__icontains=query)

        departments = departments.order_by("name")[:100]

        return Response({
            "count": departments.count(),
            "results": [
                {
                    "id": department.id,
                    "name": department.name,
                    "code": department.code,
                    "is_active": department.is_active,
                }
                for department in departments
            ],
        })

    if not IsDeepafyAdmin().has_permission(request, None):
        return Response(
            {"detail": "Only Deepafy Admin can create departments."},
            status=status.HTTP_403_FORBIDDEN,
        )

    data = request.data

    name = str(data.get("name") or "").strip()
    code = str(data.get("code") or "").strip()

    if not name:
        return Response(
            {"detail": "Department name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    existing = Department.objects.filter(name__iexact=name).first()

    if existing:
        return Response(
            {
                "detail": "This department already exists.",
                "department": {
                    "id": existing.id,
                    "name": existing.name,
                    "code": existing.code,
                    "is_active": existing.is_active,
                },
            },
            status=status.HTTP_409_CONFLICT,
        )

    department = Department.objects.create(
        name=name,
        code=code,
        is_active=True,
    )

    return Response(
        {
            "id": department.id,
            "name": department.name,
            "code": department.code,
            "is_active": department.is_active,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsDeepafyAdmin])
def institution_department_detail(request, department_id):
    try:
        department = Department.objects.get(id=department_id)
    except Department.DoesNotExist:
        return Response(
            {"detail": "Department not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    data = request.data

    if "name" in data:
        name = str(data.get("name") or "").strip()

        if not name:
            return Response(
                {"detail": "Department name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        duplicate = (
            Department.objects
            .filter(name__iexact=name)
            .exclude(id=department.id)
            .exists()
        )

        if duplicate:
            return Response(
                {"detail": "This department already exists."},
                status=status.HTTP_409_CONFLICT,
            )

        department.name = name

    if "code" in data:
        department.code = str(data.get("code") or "").strip()

    if "is_active" in data:
        department.is_active = bool(data.get("is_active"))

    department.save()

    return Response({
        "id": department.id,
        "name": department.name,
        "code": department.code,
        "is_active": department.is_active,
    })

@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_student_subjects(request):
    """List or create Student Subjects within the caller's allowed scope."""

    is_admin = IsDeepafyAdmin().has_permission(request, None)
    profile = None

    if not is_admin:
        try:
            profile = InstitutionProfile.objects.get(
                identity=request.user,
                is_active=True,
            )
        except InstitutionProfile.DoesNotExist:
            return Response(
                {"detail": "Active institution profile not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

    if request.method == "GET":
        query = str(request.query_params.get("q") or "").strip()
        subjects = StudentSubject.objects.filter(is_active=True)

        if is_admin:
            # Admin can inspect global and institution-owned subjects.
            scope = str(request.query_params.get("scope") or "all").strip().lower()
            if scope == "global":
                subjects = subjects.filter(institution__isnull=True)
            elif scope == "institution":
                subjects = subjects.filter(institution__isnull=False)
            elif scope != "all":
                return Response(
                    {"detail": "scope must be global, institution, or all."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            # Institution owners can see global subjects and their own subjects.
            subjects = subjects.filter(
                Q(institution__isnull=True) | Q(institution=profile)
            )

        if query:
            subjects = subjects.filter(
                Q(name__icontains=query) | Q(code__icontains=query)
            )

        subjects = subjects.order_by("name", "id")[:100]
        results = [
            {
                "id": subject.id,
                "name": subject.name,
                "code": subject.code,
                "scope": "global" if subject.institution_id is None else "institution",
                "institution_id": subject.institution_id,
            }
            for subject in subjects
        ]
        return Response({"count": len(results), "results": results})

    data = request.data
    name = str(data.get("name") or "").strip()
    code = str(data.get("code") or "").strip()

    if not name:
        return Response(
            {"detail": "Student Subject name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Every Student Subject is global, regardless of who creates it.
    duplicate_query = StudentSubject.objects.filter(name__iexact=name)

    existing = duplicate_query.first()
    if existing:
        return Response(
            {
                "detail": "This Student Subject already exists in this scope.",
                "subject": {
                    "id": existing.id,
                    "name": existing.name,
                    "code": existing.code,
                    "scope": "global" if existing.institution_id is None else "institution",
                },
            },
            status=status.HTTP_409_CONFLICT,
        )

    subject = StudentSubject.objects.create(
        name=name,
        code=code,
        institution=None,
        created_by=request.user,
    )

    return Response(
        {
            "id": subject.id,
            "name": subject.name,
            "code": subject.code,
            "scope": "global" if subject.institution_id is None else "institution",
            "institution_id": subject.institution_id,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_student_subject_detail(request, student_subject_id):
    """Update or deactivate a Student Subject within the caller's scope."""

    is_admin = IsDeepafyAdmin().has_permission(request, None)

    try:
        if not is_admin:
            return Response(
                {"detail": "Only Deepafy Admin can modify global Student Subjects."},
                status=status.HTTP_403_FORBIDDEN,
            )
        subject = StudentSubject.objects.get(id=student_subject_id)
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Active institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )
    except StudentSubject.DoesNotExist:
        return Response(
            {"detail": "Student Subject not found in your permitted scope."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        if not is_admin:
            return Response(
                {"detail": "Only Deepafy Admin can delete global Student Subjects."},
                status=status.HTTP_403_FORBIDDEN,
            )

        subject.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    data = request.data

    if "name" in data:
        name = str(data.get("name") or "").strip()
        if not name:
            return Response(
                {"detail": "Student Subject name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        duplicates = StudentSubject.objects.filter(
            name__iexact=name,
        ).exclude(id=subject.id)

        if duplicates.exists():
            return Response(
                {"detail": "This Student Subject already exists in this scope."},
                status=status.HTTP_409_CONFLICT,
            )

        subject.name = name

    if "code" in data:
        subject.code = str(data.get("code") or "").strip()

    if "is_active" in data:
        value = data.get("is_active")
        if not isinstance(value, bool):
            return Response(
                {"detail": "is_active must be true or false."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        subject.is_active = value

    subject.save()

    return Response({
        "id": subject.id,
        "name": subject.name,
        "code": subject.code,
        "is_active": subject.is_active,
        "scope": "global" if subject.institution_id is None else "institution",
        "institution_id": subject.institution_id,
    })


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([AllowAny])
def institution_subjects(request):
    """
    List the global subject catalogue or create a department-specific copy.
    Only Deepafy Admin can create global catalogue subjects.
    """

    if request.method == "GET":
        query = str(request.query_params.get("q") or "").strip()
        subjects = Subject.objects.filter(
            department__isnull=True,
            is_active=True,
        )
        if query:
            subjects = subjects.filter(name__icontains=query)
        subjects = subjects.order_by("name")

        return Response({
            "count": subjects.count(),
            "results": [
                {
                    "id": subject.id,
                    "name": subject.name,
                    "code": subject.code,
                }
                for subject in subjects
            ],
        })

    is_deepafy_admin = IsDeepafyAdmin().has_permission(request, None)
    data = request.data

    # Global catalogue creation is restricted to Deepafy Admin.
    if (
        "central_subject_id" not in data
        and is_deepafy_admin
        and data.get("department_id") in (None, "")
    ):

        name = str(data.get("name") or "").strip()
        code = str(data.get("code") or "").strip()

        if not name:
            return Response(
                {"detail": "Subject name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing = Subject.objects.filter(
            name__iexact=name,
            department__isnull=True,
        ).first()

        if existing:
            return Response(
                {
                    "detail": "This subject already exists in the Central Subject List.",
                    "subject": {
                        "id": existing.id,
                        "name": existing.name,
                        "code": existing.code,
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )

        subject = Subject.objects.create(name=name, code=code)
        return Response(
            {
                "id": subject.id,
                "name": subject.name,
                "code": subject.code,
                "department_id": None,
            },
            status=status.HTTP_201_CREATED,
        )

    # Create a separate Subject record for the selected department.
    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if institution is None:
        return Response(
            {"detail": "Institution or department-admin access not found."},
            status=status.HTTP_403_FORBIDDEN,
        )

    department_id = data.get("department_id")
    if not is_owner:
        if department_id not in (None, ""):
            try:
                if int(department_id) != assigned_department.id:
                    return Response(
                        {"detail": "You can only manage your assigned department."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
            except (TypeError, ValueError):
                return Response(
                    {"detail": "department_id must be a valid integer."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        department = assigned_department
    else:
        if department_id in (None, ""):
            if institution.departments.filter(is_active=True).exists():
                return Response(
                    {"detail": "Select a department assigned to this institution."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            department = None
        else:
            try:
                department_id = int(department_id)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "A valid department_id is required."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            department = institution.departments.filter(
                id=department_id,
                is_active=True,
            ).first()
            if department is None:
                return Response(
                    {"detail": "Select a department assigned to this institution."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

    settings_obj = InstitutionDepartmentSettings.objects.filter(
        institution=institution,
        department=department,
    ).first()
    if not is_owner and (
        not settings_obj or not settings_obj.can_manage_subjects
    ):
        return Response(
            {"detail": "You do not have permission to manage subjects."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if "central_subject_id" in data:
        try:
            central_subject_id = int(data.get("central_subject_id"))
            central_subject = Subject.objects.get(
                id=central_subject_id,
                department__isnull=True,
                is_active=True,
            )
        except (Subject.DoesNotExist, TypeError, ValueError):
            return Response(
                {"detail": "Active Central Subject not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        name = central_subject.name
        code = central_subject.code
    else:
        name = str(data.get("name") or "").strip()
        code = str(data.get("code") or "").strip()
        if not name:
            return Response(
                {"detail": "Subject name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    existing = Subject.objects.filter(
        department=department,
        name__iexact=name,
    ).first()
    if existing:
        return Response(
            {
                "detail": "This subject already exists in the selected department.",
                "subject": {
                    "id": existing.id,
                    "name": existing.name,
                    "code": existing.code,
                    "department_id": department.id if department else None,
                },
            },
            status=status.HTTP_409_CONFLICT,
        )

    subject = Subject.objects.create(
        name=name,
        code=code,
        department=department,
    )
    return Response(
        {
            "id": subject.id,
            "name": subject.name,
            "code": subject.code,
            "department_id": department.id if department else None,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_subject_detail(request, subject_id):
    try:
        subject = Subject.objects.select_related("department").get(
            id=subject_id
        )
    except Subject.DoesNotExist:
        return Response(
            {"detail": "Subject not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    is_deepafy_admin = IsDeepafyAdmin().has_permission(request, None)

    if subject.department_id is None:
        if not is_deepafy_admin:
            return Response(
                {"detail": "Only Deepafy Admin can manage global catalogue subjects."},
                status=status.HTTP_403_FORBIDDEN,
            )
    else:
        institution, assigned_department, is_owner = (
            get_institution_department_access(request)
        )
        if institution is None:
            return Response(
                {"detail": "Institution or department-admin access not found."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not institution.departments.filter(
            id=subject.department_id,
            is_active=True,
        ).exists():
            return Response(
                {"detail": "Subject does not belong to your institution."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not is_owner and assigned_department.id != subject.department_id:
            return Response(
                {"detail": "You can only manage subjects in your assigned department."},
                status=status.HTTP_403_FORBIDDEN,
            )

        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=subject.department,
        ).first()
        if not is_owner and (
            not settings_obj or not settings_obj.can_manage_subjects
        ):
            return Response(
                {"detail": "You do not have permission to manage subjects."},
                status=status.HTTP_403_FORBIDDEN,
            )

    data = request.data

    if "name" in data:
        name = str(data.get("name") or "").strip()
        if not name:
            return Response(
                {"detail": "Subject name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        duplicate = Subject.objects.filter(
            name__iexact=name,
            department_id=subject.department_id,
        ).exclude(id=subject.id).exists()

        if duplicate:
            return Response(
                {"detail": "This subject already exists in this catalogue or department."},
                status=status.HTTP_409_CONFLICT,
            )
        subject.name = name

    if "code" in data:
        subject.code = str(data.get("code") or "").strip()

    if "is_active" in data:
        subject.is_active = bool(data.get("is_active"))

    subject.save()

    return Response({
        "id": subject.id,
        "name": subject.name,
        "code": subject.code,
        "is_active": subject.is_active,
        "department_id": subject.department_id,
    })


@api_view(["GET", "POST", "PATCH"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_staff_services(request):
    """
    List or create institution-specific staff service records.

    The authenticated user must own the institution profile.
    """

    profile, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if profile is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if request.method == "GET":
        sync_staff_retirement_status(profile)

        services = (
            InstitutionStaffService.objects
            .filter(
                institution=profile,
                is_active=True,
            )
            .select_related("identity", "identity__personal_account")
            .order_by("-joining_date", "identity_id")
        )

        if not is_owner:
            services = services.filter(
                department=assigned_department.name
            )

        results = [
            {
                "id": service.id,
                "identity_id": service.identity_id,
                "username": service.identity.username,
                "first_name": service.identity.first_name,
                "last_name": service.identity.last_name,
                "profile_photo": (
                    service.identity.personal_account.profile_photo.url
                    if (
                        hasattr(service.identity, "personal_account")
                        and service.identity.personal_account.profile_photo
                    )
                    else None
                ),
                "cover_photo": (
                    service.identity.personal_account.cover_photo.url
                    if (
                        hasattr(service.identity, "personal_account")
                        and service.identity.personal_account.cover_photo
                    )
                    else None
                ),
                "educational_qualifications": [
                    {
                        "education_level": academic.education_level,
                        "degree_certificate": academic.degree_certificate,
                        "field_of_study": academic.field_of_study,
                        "specialization": academic.specialization,
                        "start_year": academic.start_year,
                        "end_year": academic.end_year,
                    }
                    for academic in AcademicBackground.objects.filter(
                        personal_account__identity=service.identity,
                        visibility=AcademicBackground.Visibility.PUBLIC,
                        is_active=True,
                    ).order_by(
                        "display_order",
                        "-end_year",
                        "-start_year",
                    )
                ],
                "designation": service.designation,
                "person_type": service.person_type,
                "department": service.department,
                "employment_type": service.employment_type,
                "joining_date": service.joining_date,
                "retirement_date": service.retirement_date,
                "leaving_date": service.leaving_date,
                "passing_date": service.passing_date,
                "status": service.status,
                "bio": service.bio,
                "subjects": [
                    {
                        "id": subject.id,
                        "name": subject.name,
                        "code": subject.code,
                    }
                    for subject in service.subjects.filter(
                        is_active=True
                    ).order_by("name")
                ],
            }
            for service in services
        ]

        return Response({
            "count": len(results),
            "results": results,
        })

    if request.method == "PATCH":
        data = request.data
        try:
            staff_id = int(data.get("id"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "A valid staff id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        service = InstitutionStaffService.objects.filter(
            id=staff_id,
            institution=profile,
            is_active=True,
        ).first()

        if service is None:
            return Response(
                {"detail": "Staff record not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not is_owner:
            target_department = str(
                data.get("department", service.department) or ""
            ).strip()

            if (
                not has_department_staff_management_permission(
                    profile, request.user, service.department
                )
                or not has_department_staff_management_permission(
                    profile, request.user, target_department
                )
            ):
                return Response(
                    {"detail": "You do not have permission to manage staff in this department."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        if "person_type" in data:
            person_type = str(data.get("person_type") or "").strip().upper()
            if person_type not in {"TEACHER", "STAFF"}:
                return Response({"detail": "person_type must be TEACHER or STAFF."}, status=status.HTTP_400_BAD_REQUEST)
            service.person_type = person_type

        allowed_fields = (
            "designation", "department", "employment_type",
            "joining_date", "retirement_date", "leaving_date",
            "passing_date", "bio",
        )
        for field in allowed_fields:
            if field in data:
                setattr(service, field, data.get(field) or None if field in (
                    "retirement_date", "leaving_date", "passing_date"
                ) else data.get(field))

        if "status" in data:
            valid_statuses = {
                choice[0] for choice in InstitutionStaffService.STATUS_CHOICES
            }
            if data["status"] not in valid_statuses:
                return Response(
                    {"detail": "Invalid staff status."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            service.status = data["status"]

        if (
            service.status == InstitutionStaffService.STATUS_FORMER
            and not service.leaving_date
        ) or (
            service.status == InstitutionStaffService.STATUS_RETIRED
            and not service.retirement_date
        ) or (
            service.status == InstitutionStaffService.STATUS_IN_MEMORY
            and not service.passing_date
        ):
            return Response(
                {"detail": "The date required for the selected staff status is missing."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        subjects = None
        if "subject_ids" in data:
            raw_ids = data.get("subject_ids") or []
            if not isinstance(raw_ids, list):
                return Response(
                    {"detail": "subject_ids must be a list."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                subject_ids = list({int(value) for value in raw_ids})
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid subject IDs."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            subjects = Subject.objects.filter(id__in=subject_ids, is_active=True)
            if subjects.count() != len(subject_ids):
                return Response(
                    {"detail": "One or more selected subjects are invalid."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        with transaction.atomic():
            service.save()
            if subjects is not None:
                service.subjects.set(subjects)

        return Response({
            "id": service.id,
            "identity_id": service.identity_id,
            "username": service.identity.username,
            "designation": service.designation,
                "person_type": service.person_type,
            "department": service.department,
            "employment_type": service.employment_type,
            "joining_date": service.joining_date,
            "retirement_date": service.retirement_date,
            "leaving_date": service.leaving_date,
            "passing_date": service.passing_date,
            "status": service.status,
            "bio": service.bio,
        })

    data = request.data

    if not is_owner and not has_department_staff_management_permission(
        profile,
        request.user,
        data.get("department"),
    ):
        return Response(
            {"detail": "You do not have permission to manage staff in this department."},
            status=status.HTTP_403_FORBIDDEN,
        )

    try:
        identity_id = int(data.get("identity_id"))
    except (TypeError, ValueError):
        return Response(
            {"detail": "A valid identity_id is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        identity = UserIdentity.objects.get(
            id=identity_id,
            is_active=True,
        )
    except UserIdentity.DoesNotExist:
        return Response(
            {"detail": "Deepafy Identity not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    person_type = str(data.get("person_type") or "").strip().upper()
    if person_type not in {"TEACHER", "STAFF"}:
        return Response({"detail": "Select a valid person_type: TEACHER or STAFF."}, status=status.HTTP_400_BAD_REQUEST)

    designation = str(
        data.get("designation") or ""
    ).strip()

    joining_date = data.get("joining_date")

    if not designation or not joining_date:
        return Response(
            {
                "detail": (
                    "Designation and joining_date are required."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    staff_status = data.get(
        "status",
        InstitutionStaffService.STATUS_RUNNING,
    )

    valid_statuses = {
        choice[0]
        for choice in InstitutionStaffService.STATUS_CHOICES
    }

    if staff_status not in valid_statuses:
        return Response(
            {"detail": "Invalid staff status."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    leaving_date = data.get("leaving_date") or None
    retirement_date = data.get("retirement_date") or None
    passing_date = data.get("passing_date") or None

    if (
        staff_status == InstitutionStaffService.STATUS_FORMER
        and not leaving_date
    ):
        return Response(
            {"detail": "Leaving date is required for Former Staff."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        staff_status == InstitutionStaffService.STATUS_RETIRED
        and not retirement_date
    ):
        return Response(
            {
                "detail": (
                    "Retirement date is required for Retired Alumni."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        staff_status == InstitutionStaffService.STATUS_IN_MEMORY
        and not passing_date
    ):
        return Response(
            {
                "detail": (
                    "Passing date is required for In Memory."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    raw_subject_ids = data.get("subject_ids", [])

    if raw_subject_ids in (None, ""):
        raw_subject_ids = []

    if not isinstance(raw_subject_ids, list):
        return Response(
            {"detail": "subject_ids must be a list."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        subject_ids = list({
            int(subject_id)
            for subject_id in raw_subject_ids
        })
    except (TypeError, ValueError):
        return Response(
            {"detail": "subject_ids must contain valid IDs."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    subjects = Subject.objects.filter(
        id__in=subject_ids,
        is_active=True,
    )

    if subjects.count() != len(subject_ids):
        return Response(
            {"detail": "One or more selected subjects are invalid."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if InstitutionStaffService.objects.filter(
        institution=profile,
        identity=identity,
    ).exists():
        return Response(
            {
                "detail": (
                    "This Deepafy person is already "
                    "connected to this institution."
                )
            },
            status=status.HTTP_409_CONFLICT,
        )

    service = InstitutionStaffService.objects.create(
        institution=profile,
        identity=identity,
        person_type=person_type,
        designation=designation,
        department=str(
            data.get("department") or ""
        ).strip(),
        employment_type=str(
            data.get("employment_type") or ""
        ).strip(),
        joining_date=joining_date,
        retirement_date=retirement_date,
        leaving_date=leaving_date,
        passing_date=passing_date,
        status=staff_status,
        bio=str(
            data.get("bio") or ""
        ).strip(),
    )

    service.subjects.set(subjects)

    return Response(
        {
            "id": service.id,
            "identity_id": service.identity_id,
            "username": identity.username,
            "first_name": identity.first_name,
            "last_name": identity.last_name,
            "designation": service.designation,
                "person_type": service.person_type,
            "department": service.department,
            "employment_type": service.employment_type,
            "joining_date": service.joining_date,
            "retirement_date": service.retirement_date,
            "leaving_date": service.leaving_date,
            "passing_date": service.passing_date,
            "status": service.status,
            "bio": service.bio,
            "subjects": [
                {
                    "id": subject.id,
                    "name": subject.name,
                    "code": subject.code,
                }
                for subject in service.subjects.filter(
                    is_active=True
                ).order_by("name")
            ],
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "POST", "PATCH"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_unclaimed_staff(request):
    """
    List or create manual institution staff records.

    These records are for people who are not yet connected to a
    Deepafy Identity. Cover photo and Deepafy identity are not used.
    """

    profile, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if profile is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if request.method == "GET":
        sync_staff_retirement_status(profile)

        people = (
            UnclaimedPerson.objects
            .filter(
                institution=profile,
                is_active=True,
            )
            .order_by("-joining_date", "full_name")
        )

        if not is_owner:
            people = people.filter(
                department=assigned_department.name
            )

        results = [
            {
                "id": person.id,
                "full_name": person.full_name,
                "profile_photo": (
                    person.profile_photo.url
                    if person.profile_photo
                    else None
                ),
                "designation": person.designation,
                "person_type": person.person_type,
                "department": person.department,
                "employment_type": person.employment_type,
                "joining_date": person.joining_date,
                "retirement_date": person.retirement_date,
                "leaving_date": person.leaving_date,
                "passing_date": person.passing_date,
                "status": person.status,
                "bio": person.bio,
                "educational_qualifications": [
                    {
                        "education_level": qualification.education_level,
                        "degree_certificate": qualification.degree_certificate,
                        "field_of_study": qualification.field_of_study,
                        "specialization": qualification.specialization,
                        "start_year": qualification.start_year,
                        "end_year": qualification.end_year,
                    }
                    for qualification in person.educational_qualifications.all()
                ],
            }
            for person in people
        ]

        return Response({
            "count": len(results),
            "results": results,
        })

    if request.method == "PATCH":
        data = request.data
        try:
            staff_id = int(data.get("id"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "A valid staff id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        person = UnclaimedPerson.objects.filter(
            id=staff_id,
            institution=profile,
            is_active=True,
        ).first()

        if person is None:
            return Response(
                {"detail": "Staff record not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not is_owner:
            target_department = str(
                data.get("department", person.department) or ""
            ).strip()

            if (
                not has_department_staff_management_permission(
                    profile, request.user, person.department
                )
                or not has_department_staff_management_permission(
                    profile, request.user, target_department
                )
            ):
                return Response(
                    {"detail": "You do not have permission to manage staff in this department."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        if "person_type" in data:
            person_type = str(data.get("person_type") or "").strip().upper()
            if person_type not in {"TEACHER", "STAFF"}:
                return Response({"detail": "person_type must be TEACHER or STAFF."}, status=status.HTTP_400_BAD_REQUEST)
            person.person_type = person_type

        allowed_fields = (
            "full_name", "designation", "department", "employment_type",
            "joining_date", "retirement_date", "leaving_date",
            "passing_date", "bio",
        )
        for field in allowed_fields:
            if field in data:
                setattr(person, field, data.get(field) or None if field in (
                    "retirement_date", "leaving_date", "passing_date"
                ) else data.get(field))

        if "status" in data:
            valid_statuses = {
                choice[0] for choice in UnclaimedPerson.STATUS_CHOICES
            }
            if data["status"] not in valid_statuses:
                return Response(
                    {"detail": "Invalid staff status."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            person.status = data["status"]

        if (
            person.status == UnclaimedPerson.STATUS_FORMER
            and not person.leaving_date
        ) or (
            person.status == UnclaimedPerson.STATUS_RETIRED
            and not person.retirement_date
        ) or (
            person.status == UnclaimedPerson.STATUS_IN_MEMORY
            and not person.passing_date
        ):
            return Response(
                {"detail": "The date required for the selected staff status is missing."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        qualifications = None
        if "educational_qualifications" in data:
            qualifications = data.get("educational_qualifications") or []
            if isinstance(qualifications, str):
                try:
                    qualifications = json.loads(qualifications)
                except (TypeError, ValueError):
                    return Response(
                        {"detail": "Invalid educational qualifications."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            if not isinstance(qualifications, list):
                return Response(
                    {"detail": "Educational qualifications must be a list."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            prepared_qualifications = []
            for item in qualifications:
                if not isinstance(item, dict):
                    continue
                level = str(item.get("education_level") or "").strip()
                degree = str(item.get("degree_certificate") or "").strip()
                if not level or not degree:
                    continue
                prepared_qualifications.append({
                    "education_level": level,
                    "degree_certificate": degree,
                    "field_of_study": str(item.get("field_of_study") or "").strip(),
                    "specialization": str(item.get("specialization") or "").strip(),
                    "start_year": item.get("start_year") or None,
                    "end_year": item.get("end_year") or None,
                })

        with transaction.atomic():
            person.save()

            if qualifications is not None:
                person.educational_qualifications.all().delete()
                for item in prepared_qualifications:
                    UnclaimedPersonQualification.objects.create(
                        person=person,
                        **item,
                    )

        return Response({
            "id": person.id,
            "full_name": person.full_name,
            "designation": person.designation,
                "person_type": person.person_type,
            "department": person.department,
            "employment_type": person.employment_type,
            "joining_date": person.joining_date,
            "retirement_date": person.retirement_date,
            "leaving_date": person.leaving_date,
            "passing_date": person.passing_date,
            "status": person.status,
            "bio": person.bio,
        })

    data = request.data

    if not is_owner and not has_department_staff_management_permission(
        profile,
        request.user,
        data.get("department"),
    ):
        return Response(
            {"detail": "You do not have permission to manage staff in this department."},
            status=status.HTTP_403_FORBIDDEN,
        )

    full_name = str(data.get("full_name") or "").strip()
    person_type = str(data.get("person_type") or "").strip().upper()
    if person_type not in {"TEACHER", "STAFF"}:
        return Response({"detail": "Select a valid person_type: TEACHER or STAFF."}, status=status.HTTP_400_BAD_REQUEST)
    designation = str(data.get("designation") or "").strip()
    joining_date = data.get("joining_date")

    if not full_name or not designation or not joining_date:
        return Response(
            {
                "detail": (
                    "Full name, designation and joining_date are required."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    staff_status = data.get(
        "status",
        UnclaimedPerson.STATUS_RUNNING,
    )

    valid_statuses = {
        choice[0]
        for choice in UnclaimedPerson.STATUS_CHOICES
    }

    if staff_status not in valid_statuses:
        return Response(
            {"detail": "Invalid staff status."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    leaving_date = data.get("leaving_date") or None
    retirement_date = data.get("retirement_date") or None
    passing_date = data.get("passing_date") or None

    if (
        staff_status == UnclaimedPerson.STATUS_FORMER
        and not leaving_date
    ):
        return Response(
            {"detail": "Leaving date is required for Former Staff."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        staff_status == UnclaimedPerson.STATUS_RETIRED
        and not retirement_date
    ):
        return Response(
            {
                "detail": (
                    "Retirement date is required for Retired Alumni."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        staff_status == UnclaimedPerson.STATUS_IN_MEMORY
        and not passing_date
    ):
        return Response(
            {
                "detail": "Passing date is required for In Memory."
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    profile_photo = request.FILES.get("profile_photo")

    person = UnclaimedPerson.objects.create(
        institution=profile,
        full_name=full_name,
        profile_photo=profile_photo,
        person_type=person_type,
        designation=designation,
        department=str(data.get("department") or "").strip(),
        employment_type=str(
            data.get("employment_type") or ""
        ).strip(),
        joining_date=joining_date,
        retirement_date=retirement_date,
        leaving_date=leaving_date,
        passing_date=passing_date,
        status=staff_status,
        bio=str(data.get("bio") or "").strip(),
    )

    # Save educational qualifications for manually added staff.
    educational_qualifications = data.get(
        "educational_qualifications",
        []
    )

    if isinstance(educational_qualifications, str):
        try:
            educational_qualifications = json.loads(
                educational_qualifications
            )
        except (TypeError, ValueError):
            educational_qualifications = []

    if isinstance(educational_qualifications, list):
        for qualification in educational_qualifications:
            if not isinstance(qualification, dict):
                continue

            education_level = str(
                qualification.get("education_level") or ""
            ).strip()

            degree_certificate = str(
                qualification.get("degree_certificate") or ""
            ).strip()

            if not education_level or not degree_certificate:
                continue

            start_year = qualification.get("start_year") or None
            end_year = qualification.get("end_year") or None

            UnclaimedPersonQualification.objects.create(
                person=person,
                education_level=education_level,
                degree_certificate=degree_certificate,
                field_of_study=str(
                    qualification.get("field_of_study") or ""
                ).strip(),
                specialization=str(
                    qualification.get("specialization") or ""
                ).strip(),
                start_year=start_year,
                end_year=end_year,
            )

    return Response(
        {
            "id": person.id,
            "full_name": person.full_name,
            "profile_photo": (
                person.profile_photo.url
                if person.profile_photo
                else None
            ),
            "designation": person.designation,
                "person_type": person.person_type,
            "department": person.department,
            "employment_type": person.employment_type,
            "joining_date": person.joining_date,
            "retirement_date": person.retirement_date,
            "leaving_date": person.leaving_date,
            "passing_date": person.passing_date,
            "status": person.status,
            "bio": person.bio,
            "educational_qualifications": [
                {
                    "education_level": qualification.education_level,
                    "degree_certificate": qualification.degree_certificate,
                    "field_of_study": qualification.field_of_study,
                    "specialization": qualification.specialization,
                    "start_year": qualification.start_year,
                    "end_year": qualification.end_year,
                }
                for qualification in person.educational_qualifications.all()
            ],
        },
        status=status.HTTP_201_CREATED,
    )


def extract_map_coordinates(map_url):
    decoded_url = map_url.replace('\u0026', '&')
    parsed = urlparse(decoded_url)
    query_params = parse_qs(parsed.query)

    def valid_coordinates(lat, lon):
        try:
            lat_value = float(lat)
            lon_value = float(lon)
        except (TypeError, ValueError):
            return None

        if -90 <= lat_value <= 90 and -180 <= lon_value <= 180:
            return lat_value, lon_value
        return None

    coordinate_pattern = re.compile(
        r'(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)'
    )

    for key in ('center', 'll', 'q', 'query'):
        for value in query_params.get(key, []):
            match = coordinate_pattern.search(value)
            if match:
                coordinates = valid_coordinates(match.group(1), match.group(2))
                if coordinates:
                    return coordinates

    match = re.search(
        r'/@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)',
        decoded_url,
    )
    if match:
        coordinates = valid_coordinates(match.group(1), match.group(2))
        if coordinates:
            return coordinates

    match = coordinate_pattern.search(decoded_url)
    if match:
        coordinates = valid_coordinates(match.group(1), match.group(2))
        if coordinates:
            return coordinates

    return None


@api_view(["GET"])
def institution_authority_list(request):
    """
    Return active authorities/boards configured for an
    institution's country and institution type.
    """

    country_id = request.GET.get("country")
    institution_type_id = request.GET.get("institution_type")

    queryset = InstitutionAuthority.objects.filter(
        is_active=True
    ).prefetch_related(
        "institution_types"
    )

    if country_id:
        queryset = queryset.filter(
            country_id=country_id
        )

    if institution_type_id:
        queryset = queryset.filter(
            institution_types__id=institution_type_id
        ).distinct()

    result = {
        "education_boards": [],
        "academic_affiliations": [],
        "regulatory_authorities": [],
        "governing_authorities": [],
    }

    for authority in queryset.order_by(
        "display_order",
        "name",
    ):
        item = {
            "id": authority.id,
            "name": authority.name,
            "short_name": authority.short_name,
            "code": authority.code,
            "relationship_type": authority.relationship_type,
        }

        if authority.relationship_type == "education_board":
            result["education_boards"].append(item)

        elif authority.relationship_type == "academic_affiliation":
            result["academic_affiliations"].append(item)

        elif authority.relationship_type == "regulatory_authority":
            result["regulatory_authorities"].append(item)

        elif authority.relationship_type == "governing_authority":
            result["governing_authorities"].append(item)

    return Response({
        "country": country_id,
        "institution_type": institution_type_id,
        "results": result,
    })


@api_view(["GET"])
def institution_type_list(request):
    groups = InstitutionTypeGroup.objects.filter(
        is_active=True
    ).prefetch_related("institution_types")

    data = []

    for group in groups:
        types = [
            {
                "id": institution_type.id,
                "name": institution_type.name,
            }
            for institution_type in group.institution_types.all()
            if institution_type.is_active
        ]

        if types:
            data.append(
                {
                    "id": group.id,
                    "name": group.name,
                    "types": types,
                }
            )

    return Response(
        {
            "groups": data,
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def institution_profile_by_username(request, username):
    from .models import InstitutionProfile

    try:
        profile = (
            InstitutionProfile.objects
            .select_related(
                "identity",
                "institution_type",
                "institution_type__group",
                "country",
                "administrative_location",
            )
            .get(
                identity__username=username,
                identity__is_active=True,
                is_active=True,
            )
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=404,
        )

    location = profile.administrative_location

    location_hierarchy = []
    current_location = location

    while current_location:
        location_hierarchy.append({
            "id": str(current_location.location_id),
            "name": current_location.name,
            "level": current_location.level.level,
            "level_name": current_location.level.name,
        })
        current_location = current_location.parent

    return Response(
        {
            "user_id": str(profile.identity.user_id),
            "username": profile.identity.username,
            "institution_name": profile.institution_name,
            "institution_type": {
                "id": profile.institution_type.id,
                "name": profile.institution_type.name,
                "group": profile.institution_type.group.name,
            },
            "institution_types": [
                {
                    "id": item.id,
                    "name": item.name,
                    "group": item.group.name,
                }
                for item in profile.institution_types.select_related("group").all()
            ],
            "established_year": profile.established_year,
            "tagline": profile.tagline,
            "description": profile.description,
            "mission": profile.mission,
            "vision": profile.vision,
            "total_students": profile.total_students,
            "total_teachers": profile.total_teachers,
            "total_staff": profile.total_staff,
            "teacher_student_ratio": (
                round(profile.total_students / profile.total_teachers, 2)
                if profile.total_students is not None and profile.total_teachers
                else None
            ),
            "management_type": profile.management_type,
            "mpo_status": profile.mpo_status,
            "institution_code": profile.institution_code,
            "global_identity_code": profile.global_identity_code,
            "eiin": profile.eiin,
            "affiliation_board": profile.affiliation_board,
            "affiliations": [
                {
                    "id": authority.id,
                    "name": authority.name,
                    "short_name": authority.short_name,
                    "code": authority.code,
                    "relationship_type": authority.relationship_type,
                }
                for authority in profile.affiliations.filter(is_active=True).order_by(
                    "display_order", "name"
                )
            ],
            "map_location_url": profile.map_location_url,
            "map_latitude": float(profile.map_latitude) if profile.map_latitude is not None else None,
            "map_longitude": float(profile.map_longitude) if profile.map_longitude is not None else None,
            "country": {
                "id": profile.country.id,
                "name": profile.country.name,
                "code": profile.country.code,
            },
            "administrative_location": (
                {
                    "id": str(location.location_id),
                    "name": location.name,
                    "level": location.level.level,
                    "level_name": location.level.name,
                }
                if location
                else None
            ),
            "location_hierarchy": location_hierarchy,
            "full_address": profile.full_address,
            "website": profile.website,
            "email": profile.email,
            "phone": profile.phone,
            "logo": request.build_absolute_uri(profile.logo.url)
            if profile.logo
            else None,
            "cover_photo": request.build_absolute_uri(profile.cover_photo.url)
            if profile.cover_photo
            else None,
            "featured_image": request.build_absolute_uri(profile.featured_image.url)
            if profile.featured_image
            else None,
            "background_color": profile.background_color,
            "background_image_opacity": profile.background_image_opacity,
            "background_image": (
                request.build_absolute_uri(profile.background_image.url)
                if profile.background_image
                else None
            ),
            "tab_colors": profile.tab_colors,
            "tab_backgrounds": serialize_institution_tab_backgrounds(request, profile.tab_backgrounds),
            "is_verified": profile.is_verified,
        }
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_previous_search(request):
    """
    Search active Deepafy institutions for previous-institution selection.

    Searchable identifiers:
    - Username
    - EIIN
    - Institution Code
    - Global Institution Identity (GIID)

    Internal InstitutionProfile ID is intentionally never exposed.
    """

    query = str(request.query_params.get("q", "")).strip()

    if len(query) < 2:
        return Response(
            {
                "count": 0,
                "results": [],
            },
            status=status.HTTP_200_OK,
        )

    profiles = (
        InstitutionProfile.objects
        .select_related(
            "identity",
            "institution_type",
        )
        .filter(
            is_active=True,
            identity__is_active=True,
        )
        .filter(
            Q(identity__username__icontains=query)
            | Q(eiin__icontains=query)
            | Q(institution_code__icontains=query)
            | Q(global_identity_code__icontains=query)
        )
        .order_by("institution_name")[:20]
    )

    results = []

    for profile in profiles:
        results.append(
            {
                "username": profile.identity.username,
                "institution_name": profile.institution_name,
                "eiin": profile.eiin or "",
                "institution_code": profile.institution_code or "",
                "global_identity_code": profile.global_identity_code or "",
                "institution_type": (
                    profile.institution_type.name
                    if profile.institution_type
                    else ""
                ),
            }
        )

    return Response(
        {
            "count": len(results),
            "results": results,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_global_identity_check(request):
    code = str(request.query_params.get("code", "")).strip().upper()

    if not code:
        return Response(
            {
                "available": False,
                "detail": "Global Identity Code is required.",
            },
            status=400,
        )

    if not re.fullmatch(r"[A-Z0-9]{3,8}", code):
        return Response(
            {
                "available": False,
                "detail": "Global Identity Code must be 3 to 8 English letters or numbers.",
            },
            status=400,
        )

    existing = InstitutionProfile.objects.filter(
        global_identity_code=code,
        is_active=True,
    ).first()

    if existing is None:
        return Response({
            "available": True,
            "code": code,
        })

    if existing.identity_id == request.user.id:
        return Response({
            "available": True,
            "code": code,
            "current": True,
        })

    return Response({
        "available": False,
        "code": code,
    })


INSTITUTION_PROFILE_BACKGROUND_TABS = (
    "Overview",
    "About",
    "Mission & Vision",
    "Academic",
    "Attendance",
    "Department",
    "Students",
    "Teachers & Staff",
    "Alumni",
    "Results",
    "Student Subjects",
    "Facilities",
    "Activities",
    "Ujjol Mukh",
    "Gallery",
    "Contact",
)


def serialize_institution_tab_backgrounds(request, backgrounds):
    serialized = {}

    for tab_name, settings in (backgrounds or {}).items():
        if not isinstance(settings, dict):
            continue

        item = dict(settings)
        image_path = item.get("background_image")

        if image_path:
            item["background_image"] = request.build_absolute_uri(
                default_storage.url(image_path)
            )

        serialized[tab_name] = item

    return serialized


def feature_access_error(access, feature_label):
    if access["access"] == "error":
        return Response(
            {
                "detail": access["detail"],
                "feature_key": access["feature_key"],
            },
            status=access.get("status_code") or 400,
        )

    if access["access"] == "locked":
        return Response(
            {"detail": f"Premium access required for {feature_label}."},
            status=403,
        )

    return None


@api_view(["GET", "PUT"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_appearance_update(request):
    try:
        profile = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=404,
        )

    if request.method == "GET":
        return Response({
            "background_color": profile.background_color,
            "background_image_opacity": profile.background_image_opacity,
            "background_image": (
                request.build_absolute_uri(profile.background_image.url)
                if profile.background_image
                else None
            ),
            "tab_backgrounds": serialize_institution_tab_backgrounds(request, profile.tab_backgrounds),
        })

    tab_name = request.data.get("tab_name")
    tab_image = request.FILES.get("tab_background_image")

    if tab_name is not None or tab_image is not None:
        if tab_name not in INSTITUTION_PROFILE_BACKGROUND_TABS:
            return Response(
                {"detail": "Invalid institution profile tab."},
                status=400,
            )

        backgrounds = dict(profile.tab_backgrounds or {})
        tab_settings = dict(backgrounds.get(tab_name) or {})

        tab_color = request.data.get("tab_background_color")
        tab_opacity = request.data.get("tab_background_image_opacity")

        if tab_color is not None:
            color_access = get_feature_access(
                request,
                "institution_background_color",
                account_type="institution",
            )
            access_error = feature_access_error(color_access, "Background Color")
            if access_error:
                return access_error

            if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(tab_color)):
                return Response(
                    {"detail": "Background color must be a valid 6-digit HEX color."},
                    status=400,
                )

            tab_settings["background_color"] = tab_color
            tab_settings.pop("background_image", None)

        if tab_opacity is not None:
            try:
                opacity_value = int(tab_opacity)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Background image transparency must be an integer between 0 and 100."},
                    status=400,
                )

            if isinstance(tab_opacity, bool) or not 0 <= opacity_value <= 100:
                return Response(
                    {"detail": "Background image transparency must be between 0 and 100."},
                    status=400,
                )

            tab_settings["background_image_opacity"] = opacity_value

        if tab_image:
            image_access = get_feature_access(
                request,
                "institution_background_image",
                account_type="institution",
            )
            access_error = feature_access_error(image_access, "Background Image")
            if access_error:
                return access_error

            try:
                processed_image = process_image(tab_image, preset="background")
            except ValueError as error:
                return Response(
                    {"detail": str(error)},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            file_path = default_storage.save(
                f"institution_tab_backgrounds/{profile.pk}/{processed_image.name}",
                processed_image,
            )
            tab_settings["background_image"] = file_path
            tab_settings.pop("background_color", None)

        if not any(
            key in request.data
            for key in ("tab_background_color", "tab_background_image_opacity")
        ) and not tab_image:
            return Response(
                {"detail": "No tab background settings were provided."},
                status=400,
            )

        backgrounds[tab_name] = tab_settings
        profile.tab_backgrounds = backgrounds
        profile.save(update_fields=["tab_backgrounds"])

        return Response({
            "tab_name": tab_name,
            "tab_backgrounds": serialize_institution_tab_backgrounds(
                request,
                profile.tab_backgrounds,
            ),
        })

    color_access = get_feature_access(
        request,
        "institution_background_color",
        account_type="institution",
    )

    image_access = get_feature_access(
        request,
        "institution_background_image",
        account_type="institution",
    )

    background_color = request.data.get("background_color")
    background_image_opacity = request.data.get("background_image_opacity")

    if background_image_opacity is not None:
        try:
            opacity_value = int(background_image_opacity)
        except (TypeError, ValueError):
            return Response({"detail": "Background image transparency must be an integer between 0 and 100."}, status=400)
        if isinstance(background_image_opacity, bool) or not 0 <= opacity_value <= 100:
            return Response({"detail": "Background image transparency must be between 0 and 100."}, status=400)
        profile.background_image_opacity = opacity_value

    color_access_error = feature_access_error(color_access, "Background Color")
    if color_access_error and background_color is not None:
        return color_access_error

    if background_color is not None:

        profile.background_color = background_color

    if "background_image" in request.FILES:
        image_access_error = feature_access_error(image_access, "Background Image")
        if image_access_error:
            return image_access_error

        profile.background_image = request.FILES["background_image"]

    update_fields = [
        "background_color",
        "background_image",
        "background_image_opacity",
    ]

    if "cover_photo" in request.FILES:
        profile.cover_photo = request.FILES["cover_photo"]
        update_fields.append("cover_photo")

    if "logo" in request.FILES:
        profile.logo = request.FILES["logo"]
        update_fields.append("logo")

    if "featured_image" in request.FILES:
        profile.featured_image = request.FILES["featured_image"]
        update_fields.append("featured_image")

    profile.save(update_fields=update_fields)

    return Response({
        "background_color": profile.background_color,
        "background_image_opacity": profile.background_image_opacity,
        "background_image": (
            request.build_absolute_uri(profile.background_image.url)
            if profile.background_image
            else None
        ),
        "cover_photo": (
            request.build_absolute_uri(profile.cover_photo.url)
            if profile.cover_photo
            else None
        ),
        "featured_image": (
            request.build_absolute_uri(profile.featured_image.url)
            if profile.featured_image
            else None
        ),
        "logo": (
            request.build_absolute_uri(profile.logo.url)
            if profile.logo
            else None
        ),
    })


@api_view(["PUT"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_profile_update(request):
    try:
        profile = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=404,
        )

    if "global_identity_code" in request.data:
        requested_code = request.data.get("global_identity_code")

        if requested_code:
            requested_code = str(requested_code).strip().upper()

        if profile.global_identity_code:
            if requested_code and requested_code != profile.global_identity_code:
                return Response(
                    {
                        "detail": "Global Identity Code cannot be changed after it has been set."
                    },
                    status=400,
                )
        elif requested_code:
            profile.global_identity_code = requested_code

    if "institution_code" in request.data:
        requested_code = request.data.get("institution_code")

        if requested_code is not None:
            requested_code = str(requested_code).strip()

        if profile.institution_code:
            if requested_code and requested_code != profile.institution_code:
                return Response(
                    {
                        "detail": "Institution Code cannot be changed after it has been set."
                    },
                    status=400,
                )
        elif requested_code:
            profile.institution_code = requested_code

    fields = [
        "institution_name",
        "established_year",
        "tagline",
        "description",
        "mission",
        "vision",
        "total_students",
        "total_teachers",
        "total_staff",
        "management_type",
        "mpo_status",
        "eiin",
        "affiliation_board",
        "full_address",
        "website",
        "email",
        "phone",
    ]

    for field in fields:
        if field in request.data:
            setattr(profile, field, request.data.get(field))

    if "institution_types" in request.data:
        values = request.data.get("institution_types")

        if isinstance(values, str):
            try:
                values = json.loads(values)
            except json.JSONDecodeError:
                return Response(
                    {"detail": "Invalid institution types format."},
                    status=400,
                )

        if not isinstance(values, list):
            return Response(
                {"detail": "Institution types must be a list."},
                status=400,
            )

        try:
            type_ids = [int(value) for value in values if value not in [None, ""]]
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid institution type."},
                status=400,
            )

        if not type_ids:
            return Response(
                {"detail": "Select at least one institution type."},
                status=400,
            )

        profile.institution_type_id = type_ids[0]
        profile.save(update_fields=["institution_type"])
        profile.institution_types.set(type_ids)

    elif "institution_type" in request.data:
        try:
            profile.institution_type_id = int(request.data.get("institution_type"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid institution type."},
                status=400,
            )

    if "country" in request.data:
        try:
            profile.country_id = int(request.data.get("country"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid country."},
                status=400,
            )

    if "administrative_location" in request.data:
        value = request.data.get("administrative_location")

        if value in [None, ""]:
            profile.administrative_location_id = None
        else:
            try:
                from companies.models import AdministrativeLocation

                location = AdministrativeLocation.objects.get(
                    location_id=str(value),
                    country_id=profile.country_id,
                    is_active=True,
                )
            except AdministrativeLocation.DoesNotExist:
                return Response(
                    {"detail": "Invalid administrative location."},
                    status=400,
                )

            profile.administrative_location_id = location.id

    if "featured_image" in request.FILES:
        profile.featured_image = request.FILES["featured_image"]

    if "map_location_url" in request.data:
        map_location_url = str(request.data.get("map_location_url") or "").strip()

        if not map_location_url:
            profile.map_location_url = ""
            profile.map_latitude = None
            profile.map_longitude = None
        else:
            parsed_url = urlparse(map_location_url)

            if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
                return Response(
                    {"detail": "Enter a valid map location URL."},
                    status=400,
                )

            coordinates = extract_map_coordinates(map_location_url)

            if not coordinates:
                return Response(
                    {
                        "detail": "Could not extract latitude and longitude from the map URL. Please use a map URL containing coordinates."
                    },
                    status=400,
                )

            profile.map_location_url = map_location_url
            profile.map_latitude = coordinates[0]
            profile.map_longitude = coordinates[1]

    # Admin-controlled Authority / Affiliation
    if "affiliation_ids" in request.data:

        raw_affiliation_ids = request.data.get("affiliation_ids")

        if isinstance(raw_affiliation_ids, str):
            try:
                raw_affiliation_ids = json.loads(raw_affiliation_ids)
            except json.JSONDecodeError:
                return Response(
                    {"detail": "Invalid affiliation IDs format."},
                    status=400,
                )

        if raw_affiliation_ids in [None, ""]:
            raw_affiliation_ids = []

        if not isinstance(raw_affiliation_ids, list):
            return Response(
                {"detail": "Affiliation IDs must be a list."},
                status=400,
            )

        try:
            affiliation_ids = [
                int(value)
                for value in raw_affiliation_ids
                if value not in [None, ""]
            ]
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid affiliation ID."},
                status=400,
            )

        authorities = InstitutionAuthority.objects.filter(
            id__in=affiliation_ids,
            country_id=profile.country_id,
            is_active=True,
        ).prefetch_related("institution_types")

        selected_type_ids = set(
            profile.institution_types.values_list("id", flat=True)
        )

        invalid_authorities = []

        for authority in authorities:
            authority_type_ids = set(
                authority.institution_types.values_list("id", flat=True)
            )

            if not authority_type_ids.intersection(selected_type_ids):
                invalid_authorities.append(authority.id)

        if invalid_authorities:
            return Response(
                {
                    "detail": (
                        "One or more selected authorities are not valid "
                        "for the selected institution type."
                    )
                },
                status=400,
            )

        if len(authorities) != len(set(affiliation_ids)):
            return Response(
                {"detail": "One or more affiliations are invalid or inactive."},
                status=400,
            )

        profile.affiliations.set(authorities)

        # New Authority/Affiliation system is now the source of truth.
        profile.affiliation_board = ""

    try:
        profile.save()
    except IntegrityError as exc:
        if "global_identity_code" in str(exc):
            return Response(
                {
                    "detail": "This Global Institution Identity Code is already in use."
                },
                status=400,
            )
        raise

    return Response({
        "institution_name": profile.institution_name,
        "institution_type": profile.institution_type_id,
        "institution_types": list(
            profile.institution_types.values_list("id", flat=True)
        ),
        "established_year": profile.established_year,
        "tagline": profile.tagline,
        "description": profile.description,
        "mission": profile.mission,
        "vision": profile.vision,
        "featured_image": (
            request.build_absolute_uri(profile.featured_image.url)
            if profile.featured_image
            else None
        ),
        "total_students": profile.total_students,
        "total_teachers": profile.total_teachers,
        "total_staff": profile.total_staff,
        "teacher_student_ratio": (
            round(profile.total_students / profile.total_teachers, 2)
            if profile.total_students is not None and profile.total_teachers
            else None
        ),
        "management_type": profile.management_type,
        "mpo_status": profile.mpo_status,
        "institution_code": profile.institution_code,
        "global_identity_code": profile.global_identity_code,
        "eiin": profile.eiin,
        "affiliation_board": profile.affiliation_board,
        "affiliations": [
            {
                "id": authority.id,
                "name": authority.name,
                "short_name": authority.short_name,
                "code": authority.code,
                "relationship_type": authority.relationship_type,
            }
            for authority in profile.affiliations.all()
        ],
        "map_location_url": profile.map_location_url,
        "map_latitude": float(profile.map_latitude) if profile.map_latitude is not None else None,
        "map_longitude": float(profile.map_longitude) if profile.map_longitude is not None else None,
        "country": profile.country_id,
        "administrative_location": profile.administrative_location_id,
        "full_address": profile.full_address,
        "website": profile.website,
        "email": profile.email,
        "phone": profile.phone,
    })

@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_student_create(request):
    """
    Create a student Basic Profile.

    Academic enrollment is intentionally NOT created here.
    Enrollment will be added later from the Student Profile.
    """
    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if institution is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=403,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()
        if not settings_obj or not settings_obj.can_manage_students:
            return Response(
                {"detail": "You do not have permission to manage students."},
                status=403,
            )

    if request.method == "GET":
        global_student_id = str(
            request.query_params.get("global_student_id", "")
        ).strip()

        # List all students belonging to the current institution.
        # A specific student is returned below when global_student_id is provided.
        if not global_student_id:
            identities_qs = institution.student_identities.select_related(
                "student"
            )

            if not is_owner:
                department_student_ids = StudentEnrollment.objects.filter(
                    institution=institution,
                    department=assigned_department,
                ).values_list("student_id", flat=True)
                identities_qs = identities_qs.filter(
                    student_id__in=department_student_ids
                )

            identities = list(identities_qs.order_by("-id"))

            student_ids = [identity.student.id for identity in identities]

            enrollments = (
                StudentEnrollment.objects
                .filter(
                    institution=institution,
                    student_id__in=student_ids,
                    **(
                        {"department": assigned_department}
                        if not is_owner
                        else {}
                    ),
                )
                .select_related(
                    "academic_session",
                    "department",
                )
                .prefetch_related(
                    "academic_values__academic_level",
                )
                .order_by("-id")
            )

            enrollment_by_student = {}

            for enrollment in enrollments:
                existing = enrollment_by_student.get(enrollment.student_id)

                if existing is None:
                    enrollment_by_student[enrollment.student_id] = enrollment
                    continue

                if (
                    enrollment.academic_session.is_current
                    and not existing.academic_session.is_current
                ):
                    enrollment_by_student[enrollment.student_id] = enrollment

            return Response(
                {
                    "found": True,
                    "students": [
                        {
                            "id": identity.student.id,
                            "global_student_id": identity.global_student_id,
                            "name": identity.student.name,
                            "father_name": identity.student.father_name,
                            "mother_name": identity.student.mother_name,
                            "gender": identity.student.gender,
                            "date_of_birth": identity.student.date_of_birth,
                            "blood_group": identity.student.blood_group,
                            "mobile": identity.student.mobile,
                            "email": identity.student.email,
                            "present_address": identity.student.present_address,
                            "permanent_address": identity.student.permanent_address,
                            "guardian_name": identity.student.guardian_name,
                            "guardian_relationship": identity.student.guardian_relationship,
                            "guardian_mobile": identity.student.guardian_mobile,
                            "guardian_email": identity.student.guardian_email,
                            "enrollment": (
                                {
                                    "id": enrollment.id,
                                    "academic_session": {
                                        "id": enrollment.academic_session.id,
                                        "name": enrollment.academic_session.name,
                                        "is_current": enrollment.academic_session.is_current,
                                    },
                                    "class_name": enrollment.class_name,
                                    "department": (
                                        {
                                            "id": enrollment.department.id,
                                            "name": enrollment.department.name,
                                            "code": enrollment.department.code,
                                        }
                                        if enrollment.department
                                        else None
                                    ),
                                    "section": enrollment.section,
                                    "roll": enrollment.roll,
                                    "admission_date": enrollment.admission_date,
                                    "status": enrollment.status,
                                    "academic_values": [
                                        {
                                            "id": academic_value.id,
                                            "academic_level_id": academic_value.academic_level.id,
                                            "type": academic_value.academic_level.level_type,
                                            "name": academic_value.academic_level.name,
                                            "parent": academic_value.academic_level.parent or None,
                                            "value": academic_value.value,
                                        }
                                        for academic_value in enrollment.academic_values.all()
                                    ],
                                }
                                if (enrollment := enrollment_by_student.get(identity.student.id))
                                else None
                            ),
                        }
                        for identity in identities
                    ],
                },
                status=200,
            )

        try:
            student = (
                Student.objects
                .prefetch_related(
                    "institution_identities__institution",
                )
                .get(global_student_id=global_student_id)
            )
        except Student.DoesNotExist:
            return Response(
                {
                    "found": False,
                    "detail": "No Deepafy student profile found.",
                },
                status=404,
            )

        identities = list(
            student.institution_identities.all()
        )

        current_identity = next(
            (
                identity
                for identity in identities
                if identity.institution_id == institution.id
            ),
            None,
        )

        def build_student_location(location):
            if not location:
                return None

            hierarchy = []
            current_location = location

            while current_location:
                hierarchy.append({
                    "id": str(current_location.location_id),
                    "name": current_location.name,
                    "level": current_location.level.level,
                    "level_name": current_location.level.name,
                })
                current_location = current_location.parent

            hierarchy.reverse()

            return {
                "country": (
                    {
                        "id": location.country.id,
                        "name": location.country.name,
                        "code": location.country.code,
                    }
                    if location.country
                    else None
                ),
                "location": {
                    "id": str(location.location_id),
                    "name": location.name,
                    "level": location.level.level,
                    "level_name": location.level.name,
                },
                "hierarchy": hierarchy,
            }

        present_location_data = build_student_location(
            student.present_location
        )
        permanent_location_data = build_student_location(
            student.permanent_location
        )

        current_student_photo = (
            StudentProfilePhoto.objects
            .filter(student=student, is_current=True)
            .order_by('-academic_year', '-created_at')
            .first()
        )

        return Response(
            {
                "found": True,
                "can_import": current_identity is None,
                "same_institution": current_identity is not None,
                "student": {
                    "id": student.id,
                    "global_student_id": (
                        current_identity.global_student_id
                        if current_identity
                        else None
                    ),
                    "name": student.name,
                    "photo": (
                        current_student_photo.photo.url
                        if current_student_photo and current_student_photo.photo
                        else None
                    ),
                    "father_name": student.father_name,
                    "mother_name": student.mother_name,
                    "gender": student.gender,
                    "date_of_birth": student.date_of_birth,
                    "blood_group": student.blood_group,
                    "mobile": student.mobile,
                    "email": student.email,
                    "present_address": student.present_address,
                    "present_location": present_location_data,
                    "permanent_address": student.permanent_address,
                    "permanent_location": permanent_location_data,
                    "guardian_name": student.guardian_name,
                    "guardian_relationship": student.guardian_relationship,
                    "guardian_mobile": student.guardian_mobile,
                    "guardian_email": student.guardian_email,
                },
                "institution_identities": [
                    {
                        "institution_id": identity.institution_id,
                        "institution_name": (
                            identity.institution.institution_name
                        ),
                        "global_student_id": identity.global_student_id,
                    }
                    for identity in identities
                ],
            },
            status=200,
        )

    if not institution.global_identity_code:
        return Response(
            {
                "detail": (
                    "Global Institution Identity must be configured "
                    "before adding students."
                )
            },
            status=400,
        )

    name = str(request.data.get("name", "")).strip()

    if not name:
        return Response(
            {
                "detail": "Student name is required.",
                "fields": ["name"],
            },
            status=400,
        )

    from django.db import transaction

    try:
        from companies.models import AdministrativeLocation

        present_location_id = request.data.get("present_location_id") or None
        permanent_location_id = request.data.get("permanent_location_id") or None

        present_location = None
        permanent_location = None

        if present_location_id:
            try:
                present_location = AdministrativeLocation.objects.get(
                    location_id=present_location_id,
                    is_active=True,
                )
            except AdministrativeLocation.DoesNotExist:
                return Response(
                    {"detail": "Invalid present address location."},
                    status=400,
                )

        if permanent_location_id:
            try:
                permanent_location = AdministrativeLocation.objects.get(
                    location_id=permanent_location_id,
                    is_active=True,
                )
            except AdministrativeLocation.DoesNotExist:
                return Response(
                    {"detail": "Invalid permanent address location."},
                    status=400,
                )

        with transaction.atomic():
            global_student_id = generate_global_student_id(institution)

            student = Student.objects.create(
                global_student_id=global_student_id,
                name=name,
                father_name=str(
                    request.data.get("father_name", "")
                ).strip(),
                mother_name=str(
                    request.data.get("mother_name", "")
                ).strip(),
                gender=str(
                    request.data.get("gender", "")
                ).strip(),
                date_of_birth=(
                    request.data.get("date_of_birth") or None
                ),
                blood_group=str(
                    request.data.get("blood_group", "")
                ).strip(),
                mobile=str(
                    request.data.get("mobile", "")
                ).strip(),
                email=str(
                    request.data.get("email", "")
                ).strip(),
                present_location=present_location,
                present_address=str(
                    request.data.get("present_address", "")
                ).strip(),
                permanent_location=permanent_location,
                permanent_address=str(
                    request.data.get("permanent_address", "")
                ).strip(),
                guardian_name=str(
                    request.data.get("guardian_name", "")
                ).strip(),
                guardian_relationship=str(
                    request.data.get("guardian_relationship", "")
                ).strip(),
                guardian_mobile=str(
                    request.data.get("guardian_mobile", "")
                ).strip(),
                guardian_email=str(
                    request.data.get("guardian_email", "")
                ).strip(),
            )

            StudentInstitutionIdentity.objects.create(
                student=student,
                institution=institution,
                global_student_id=global_student_id,
            )

            student_photo = request.FILES.get("photo")
            if student_photo:
                from django.utils import timezone

                StudentProfilePhoto.objects.create(
                    student=student,
                    academic_year=timezone.now().year,
                    photo=student_photo,
                    is_current=True,
                )

    except Exception as exc:
        return Response(
            {
                "detail": "Student profile creation failed.",
                "error": str(exc),
            },
            status=400,
        )

    return Response(
        {
            "detail": "Student profile created successfully.",
            "student": {
                "id": student.id,
                "global_student_id": student.global_student_id,
                "name": student.name,
            },
        },
        status=201,
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_student_photo_update(request, student_id):
    try:
        institution = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=404,
        )

    try:
        student = Student.objects.get(id=student_id)
    except Student.DoesNotExist:
        return Response(
            {"detail": "Student not found."},
            status=404,
        )

    if not StudentInstitutionIdentity.objects.filter(
        student=student,
        institution=institution,
    ).exists():
        return Response(
            {"detail": "Student does not belong to this institution."},
            status=403,
        )

    photo = request.FILES.get("photo")
    if not photo:
        return Response(
            {"detail": "Profile photo is required."},
            status=400,
        )

    from django.utils import timezone

    current_year = timezone.now().year

    StudentProfilePhoto.objects.filter(
        student=student,
        is_current=True,
    ).update(is_current=False)

    current_photo = StudentProfilePhoto.objects.filter(
        student=student,
        academic_year=current_year,
    ).first()

    if current_photo:
        current_photo.photo = photo
        current_photo.is_current = True
        current_photo.save(update_fields=["photo", "is_current"])
    else:
        current_photo = StudentProfilePhoto.objects.create(
            student=student,
            academic_year=current_year,
            photo=photo,
            is_current=True,
        )

    return Response(
        {
            "detail": "Student profile photo updated successfully.",
            "photo": current_photo.photo.url if current_photo.photo else None,
        },
        status=200,
    )


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_student_enrollment(request):
    """
    List or save institution-specific academic enrollment for a student.

    Enrollment is linked through the student's Global Student ID.
    """

    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if institution is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()
        if not settings_obj or not settings_obj.can_manage_students:
            return Response(
                {"detail": "You do not have permission to manage students."},
                status=status.HTTP_403_FORBIDDEN,
            )

    global_student_id = str(
        request.query_params.get("global_student_id")
        if request.method == "GET"
        else request.data.get("global_student_id", "")
    ).strip()

    if not global_student_id:
        return Response(
            {"detail": "Global Student ID is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        student = Student.objects.get(
            global_student_id=global_student_id,
        )
    except Student.DoesNotExist:
        return Response(
            {"detail": "Student not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if not StudentInstitutionIdentity.objects.filter(
        student=student,
        institution=institution,
    ).exists():
        return Response(
            {"detail": "Student does not belong to this institution."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner and not StudentEnrollment.objects.filter(
        student=student,
        institution=institution,
        department=assigned_department,
    ).exists():
        return Response(
            {
                "detail": (
                    "Student does not belong to your assigned department."
                )
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    if request.method == "GET":
        enrollments = (
            StudentEnrollment.objects
            .filter(
                student=student,
                institution=institution,
                **(
                    {"department": assigned_department}
                    if not is_owner
                    else {}
                ),
            )
            .select_related("academic_session", "department", "previous_institution_profile", "admission_type_master")
            .prefetch_related(
                "academic_values__academic_level"
            )
        )

        return Response(
            {
                "found": True,
                "global_student_id": global_student_id,
                "enrollments": [
                    {
                        "id": enrollment.id,
                        "academic_session": {
                            "id": enrollment.academic_session.id,
                            "name": enrollment.academic_session.name,
                            "start_date": enrollment.academic_session.start_date,
                            "end_date": enrollment.academic_session.end_date,
                            "status": enrollment.academic_session.status,
                            "is_current": enrollment.academic_session.is_current,
                        },
                        "class_name": enrollment.class_name,
                        "academic_period": enrollment.academic_period,
                        "academic_values": [
                            {
                                "id": academic_value.id,
                                "academic_level_id": academic_value.academic_level.id,
                                "type": academic_value.academic_level.level_type,
                                "name": academic_value.academic_level.name,
                                "parent": academic_value.academic_level.parent or None,
                                "value": academic_value.value,
                            }
                            for academic_value in enrollment.academic_values.all()
                        ],
                        "department": (
                            {
                                "id": enrollment.department.id,
                                "name": enrollment.department.name,
                                "code": enrollment.department.code,
                            }
                            if enrollment.department
                            else None
                        ),
                        "section": enrollment.section,
                        "roll": enrollment.roll,
                        "admission_date": enrollment.admission_date,
                        "previous_institution_type": enrollment.previous_institution_type,
                        "previous_institution_profile": (
                            {
                                "username": enrollment.previous_institution_profile.identity.username,
                                "institution_name": enrollment.previous_institution_profile.institution_name,
                                "eiin": enrollment.previous_institution_profile.eiin or "",
                                "institution_code": enrollment.previous_institution_profile.institution_code or "",
                                "global_identity_code": enrollment.previous_institution_profile.global_identity_code or "",
                            }
                            if enrollment.previous_institution_profile
                            else None
                        ),
                        "previous_institution_name": enrollment.previous_institution_name,
                        "previous_institution": enrollment.previous_institution,
                        "admission_type_master": (
                            {
                                "id": enrollment.admission_type_master.id,
                                "name": enrollment.admission_type_master.name,
                                "code": enrollment.admission_type_master.code,
                                "description": enrollment.admission_type_master.description,
                            }
                            if enrollment.admission_type_master
                            else None
                        ),
                        "admission_type": enrollment.admission_type,
                        "status": enrollment.status,
                    }
                    for enrollment in enrollments
                ],
            },
            status=status.HTTP_200_OK,
        )

    try:
        academic_session_id = int(
            request.data.get("academic_session_id")
        )
    except (TypeError, ValueError):
        return Response(
            {"detail": "Valid academic_session_id is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        academic_session = InstitutionAcademicSession.objects.get(
            id=academic_session_id,
            institution=institution,
        )
    except InstitutionAcademicSession.DoesNotExist:
        return Response(
            {"detail": "Academic session not found for this institution."},
            status=status.HTTP_404_NOT_FOUND,
        )

    department = None
    department_id = request.data.get("department_id")

    if not is_owner:
        department = assigned_department
        if department_id not in (None, "", 0, "0"):
            try:
                requested_department_id = int(department_id)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid department."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if requested_department_id != assigned_department.id:
                return Response(
                    {
                        "detail": (
                            "You can manage enrollments only in your "
                            "assigned department."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )
    elif department_id not in (None, "", 0, "0"):
        try:
            department = Department.objects.get(
                id=int(department_id),
                is_active=True,
            )
        except (Department.DoesNotExist, TypeError, ValueError):
            return Response(
                {"detail": "Invalid department."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    class_name = str(
        request.data.get("class_name", "")
    ).strip()

    academic_values_data = request.data.get("academic_values", [])

    if academic_values_data in (None, ""):
        academic_values_data = []

    if not isinstance(academic_values_data, list):
        return Response(
            {"detail": "academic_values must be a list."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    validated_academic_values = []

    for item in academic_values_data:
        if not isinstance(item, dict):
            return Response(
                {"detail": "Each academic value must be an object."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            academic_level_id = int(item.get("academic_level_id"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "Valid academic_level_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        academic_level = InstitutionAcademicLevel.objects.filter(
            id=academic_level_id,
            institution=institution,
        ).first()

        if academic_level is None:
            return Response(
                {
                    "detail": (
                        f"Academic level {academic_level_id} "
                        "does not belong to this institution."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        value = str(item.get("value", "")).strip()

        validated_academic_values.append(
            (academic_level, value)
        )

    dynamic_class_name = ""
    dynamic_section = ""

    for academic_level, value in validated_academic_values:
        if academic_level.level_type.strip().lower() == "class":
            dynamic_class_name = value
        elif academic_level.level_type.strip().lower() == "section":
            dynamic_section = value

    if dynamic_class_name:
        class_name = dynamic_class_name

    section = dynamic_section or str(
        request.data.get("section", "")
    ).strip()

    raw_previous_type = request.data.get("previous_institution_type")
    legacy_previous_institution = str(
        request.data.get("previous_institution", "")
    ).strip()

    if raw_previous_type in (None, "") and legacy_previous_institution:
        previous_institution_type = StudentEnrollment.PREVIOUS_INSTITUTION_MANUAL
    else:
        previous_institution_type = str(
            raw_previous_type
            or StudentEnrollment.PREVIOUS_INSTITUTION_NA
        ).strip().upper()

    valid_previous_types = {
        choice[0]
        for choice in StudentEnrollment.PREVIOUS_INSTITUTION_TYPE_CHOICES
    }

    if previous_institution_type not in valid_previous_types:
        return Response(
            {
                "detail": "Invalid previous institution type.",
                "allowed": sorted(valid_previous_types),
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    previous_institution_profile = None
    previous_institution_name = ""
    previous_institution = ""

    if previous_institution_type == StudentEnrollment.PREVIOUS_INSTITUTION_MANUAL:
        previous_institution_name = str(
            request.data.get("previous_institution_name")
            or legacy_previous_institution
            or ""
        ).strip()

        if not previous_institution_name:
            return Response(
                {
                    "detail": (
                        "Previous institution name is required "
                        "for Manual selection."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        previous_institution = previous_institution_name

    elif previous_institution_type == StudentEnrollment.PREVIOUS_INSTITUTION_DEEPAFY:
        previous_institution_username = str(
            request.data.get("previous_institution_username", "")
        ).strip().lstrip("@")

        if not previous_institution_username:
            return Response(
                {
                    "detail": (
                        "Previous institution username is required "
                        "for Deepafy Institution."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        previous_institution_profile = (
            InstitutionProfile.objects
            .select_related("identity")
            .filter(
                identity__username__iexact=previous_institution_username,
                identity__is_active=True,
                is_active=True,
            )
            .first()
        )

        if previous_institution_profile is None:
            return Response(
                {
                    "detail": "Deepafy institution not found."
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        if previous_institution_profile.id == institution.id:
            return Response(
                {
                    "detail": (
                        "Current institution cannot be selected "
                        "as the previous institution."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        previous_institution_name = (
            previous_institution_profile.institution_name
        )
        previous_institution = previous_institution_name

    raw_admission_type_master_id = request.data.get(
        "admission_type_master_id"
    )

    admission_type_master = None
    admission_type = str(
        request.data.get("admission_type", "")
    ).strip()

    if raw_admission_type_master_id not in (None, "", 0, "0"):
        try:
            admission_type_master = (
                InstitutionAdmissionType.objects.get(
                    id=int(raw_admission_type_master_id),
                    institution=institution,
                    is_active=True,
                )
            )
        except (
            InstitutionAdmissionType.DoesNotExist,
            TypeError,
            ValueError,
        ):
            return Response(
                {
                    "detail": (
                        "Invalid admission type for this institution."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        admission_type = admission_type_master.name

    status_value = str(
        request.data.get(
            "status",
            StudentEnrollment.STATUS_RUNNING,
        )
    ).strip().upper()

    valid_statuses = {
        choice[0]
        for choice in StudentEnrollment.STATUS_CHOICES
    }

    if status_value not in valid_statuses:
        return Response(
            {
                "detail": "Invalid enrollment status.",
                "allowed": sorted(valid_statuses),
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    admission_date = request.data.get("admission_date") or None

    if admission_date:
        from django.utils.dateparse import parse_date

        admission_date = parse_date(str(admission_date))

        if admission_date is None:
            return Response(
                {"detail": "Invalid admission_date. Use YYYY-MM-DD."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    enrollment, created = StudentEnrollment.objects.update_or_create(
        student=student,
        institution=institution,
        academic_session=academic_session,
        defaults={
            "class_name": class_name,
            "academic_period": str(request.data.get("academic_period", "")).strip(),
            "department": department,
            "section": section,
            "roll": str(
                request.data.get("roll", "")
            ).strip(),
            "admission_date": admission_date,
            "previous_institution_type": previous_institution_type,
            "previous_institution_profile": previous_institution_profile,
            "previous_institution_name": previous_institution_name,
            "previous_institution": previous_institution,
            "admission_type_master": admission_type_master,
            "admission_type": admission_type,
            "status": status_value,
        },
    )

    StudentEnrollmentAcademicValue.objects.filter(
        enrollment=enrollment,
    ).exclude(
        academic_level__in=[
            academic_level
            for academic_level, _ in validated_academic_values
        ]
    ).delete()

    for academic_level, value in validated_academic_values:
        StudentEnrollmentAcademicValue.objects.update_or_create(
            enrollment=enrollment,
            academic_level=academic_level,
            defaults={
                "value": value,
            },
        )

    return Response(
        {
            "detail": (
                "Academic enrollment created successfully."
                if created
                else "Academic enrollment updated successfully."
            ),
            "created": created,
            "enrollment": {
                "id": enrollment.id,
                "global_student_id": student.global_student_id,
                "academic_session": {
                    "id": academic_session.id,
                    "name": academic_session.name,
                },
                "class_name": enrollment.class_name,
                "academic_period": enrollment.academic_period,
                "academic_values": [
                    {
                        "id": academic_value.id,
                        "academic_level_id": academic_value.academic_level.id,
                        "type": academic_value.academic_level.level_type,
                        "name": academic_value.academic_level.name,
                        "parent": academic_value.academic_level.parent or None,
                        "value": academic_value.value,
                    }
                    for academic_value in enrollment.academic_values.select_related(
                        "academic_level"
                    ).all()
                ],
                "department": (
                    {
                        "id": department.id,
                        "name": department.name,
                        "code": department.code,
                    }
                    if department
                    else None
                ),
                "section": enrollment.section,
                "roll": enrollment.roll,
                "admission_date": enrollment.admission_date,
                "previous_institution_type": enrollment.previous_institution_type,
                "previous_institution_profile": (
                    {
                        "username": enrollment.previous_institution_profile.identity.username,
                        "institution_name": enrollment.previous_institution_profile.institution_name,
                        "eiin": enrollment.previous_institution_profile.eiin or "",
                        "institution_code": enrollment.previous_institution_profile.institution_code or "",
                        "global_identity_code": enrollment.previous_institution_profile.global_identity_code or "",
                    }
                    if enrollment.previous_institution_profile
                    else None
                ),
                "previous_institution_name": enrollment.previous_institution_name,
                "previous_institution": enrollment.previous_institution,
                "admission_type_master": (
                    {
                        "id": enrollment.admission_type_master.id,
                        "name": enrollment.admission_type_master.name,
                        "code": enrollment.admission_type_master.code,
                        "description": enrollment.admission_type_master.description,
                    }
                    if enrollment.admission_type_master
                    else None
                ),
                "admission_type": enrollment.admission_type,
                "status": enrollment.status,
            },
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_admission_types(request):
    """
    List or create admission types for the authenticated institution.
    """

    institution = getattr(
        request.user,
        "institution_profile",
        None,
    )

    if institution is None:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        admission_types = InstitutionAdmissionType.objects.filter(
            institution=institution,
            is_active=True,
        )

        return Response(
            [
                {
                    "id": admission_type.id,
                    "name": admission_type.name,
                    "code": admission_type.code,
                    "description": admission_type.description,
                }
                for admission_type in admission_types
            ],
            status=status.HTTP_200_OK,
        )

    name = str(request.data.get("name", "")).strip()
    code = str(request.data.get("code", "")).strip()
    description = str(request.data.get("description", "")).strip()

    if not name:
        return Response(
            {"detail": "Admission type name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    admission_type, created = InstitutionAdmissionType.objects.get_or_create(
        institution=institution,
        name=name,
        defaults={
            "code": code,
            "description": description,
        },
    )

    if not created:
        changed = False

        if code and admission_type.code != code:
            admission_type.code = code
            changed = True

        if description and admission_type.description != description:
            admission_type.description = description
            changed = True

        if changed:
            admission_type.save(
                update_fields=["code", "description", "updated_at"]
            )

    return Response(
        {
            "id": admission_type.id,
            "name": admission_type.name,
            "code": admission_type.code,
            "description": admission_type.description,
            "created": created,
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_academic_levels(request):
    """
    GET:
        Return all academic levels for the authenticated institution.

    POST:
        Create a new academic level.
    """

    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )

    if institution is None:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        levels = InstitutionAcademicLevel.objects.filter(
            institution=institution
        )

        return Response(
            [
                {
                    "id": level.id,
                    "type": level.level_type,
                    "name": level.name,
                    "parent": level.parent or None,
                }
                for level in levels
            ],
            status=status.HTTP_200_OK,
        )

    if not is_owner:
        return Response(
            {"detail": "Only the institution owner can create academic levels."},
            status=status.HTTP_403_FORBIDDEN,
        )

    level_type = str(
        request.data.get("type", "Class")
    ).strip() or "Class"

    name = str(
        request.data.get("name", "")
    ).strip()

    parent = str(
        request.data.get("parent", "")
    ).strip()

    if not name:
        return Response(
            {"detail": "Level name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    level, created = InstitutionAcademicLevel.objects.get_or_create(
        institution=institution,
        level_type=level_type,
        name=name,
        parent=parent,
    )

    return Response(
        {
            "id": level.id,
            "type": level.level_type,
            "name": level.name,
            "parent": level.parent or None,
            "created": created,
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def institution_academic_levels_public(request, username):
    """
    Public read-only academic levels for an institution homepage.
    """

    try:
        profile = InstitutionProfile.objects.get(
            identity__username=username,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    levels = InstitutionAcademicLevel.objects.filter(
        institution=profile
    )

    return Response(
        [
            {
                "id": level.id,
                "type": level.level_type,
                "name": level.name,
                "parent": level.parent or None,
            }
            for level in levels
        ],
        status=status.HTTP_200_OK,
    )


@api_view(["DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_academic_level_delete(request, level_id):

    institution = getattr(
        request.user,
        "institution_profile",
        None,
    )

    if institution is None:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    level = InstitutionAcademicLevel.objects.filter(
        id=level_id,
        institution=institution,
    ).first()

    if level is None:
        return Response(
            {"detail": "Academic level not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    level.delete()

    return Response(
        {"detail": "Academic level deleted successfully."},
        status=status.HTTP_204_NO_CONTENT,
    )

@api_view(["GET"])
@permission_classes([AllowAny])
def institution_academic_summary(request, username):
    """
    Public academic summary for the institution homepage.
    Returns the latest saved Students academic record.
    """

    try:
        profile = InstitutionProfile.objects.get(
            identity__username=username,
            identity__is_active=True,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    latest = (
        InstitutionAcademicData.objects
        .filter(
            institution=profile,
            category="Students",
        )
        .order_by("-date", "-updated_at")
        .first()
    )

    if latest is None:
        return Response(
            {
                "total": 0,
                "male": 0,
                "female": 0,
                "present": 0,
                "leave": 0,
                "absent": 0,
                "attendance_rate": 0,
                "date": None,
            },
            status=status.HTTP_200_OK,
        )

    attendance_rate = (
        round((latest.present / latest.total) * 100, 1)
        if latest.total > 0
        else 0
    )

    return Response(
        {
            "total": latest.total,
            "male": latest.male,
            "female": latest.female,
            "present": latest.present,
            "leave": latest.leave,
            "absent": latest.absent,
            "attendance_rate": attendance_rate,
            "date": latest.date.isoformat(),
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def institution_academic_overview(request, username):
    """
    Public institution overview statistics.
    Always returns today's data for Students, Teachers and Staff.
    Attendance integrations use their existing attendance records
    as the single source of truth.
    """
    from django.db.models import Q
    from django.utils import timezone
    from .models import (
        InstitutionAcademicData,
        InstitutionAttendanceSettings,
        InstitutionStaffAttendance,
        InstitutionStaffService,
        StudentAttendance,
        StudentEnrollment,
        StudentAttendanceSnapshot,
        UnclaimedPerson,
    )

    try:
        profile = InstitutionProfile.objects.get(
            identity__username=username,
            identity__is_active=True,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    today = timezone.localdate()

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=profile,
    ).first()

    student_integration_enabled = bool(
        settings_obj and settings_obj.student_attendance_enabled
    )
    staff_integration_enabled = bool(
        settings_obj and settings_obj.staff_attendance_enabled
    )

    def empty_metrics():
        return {
            "total": 0,
            "male": 0,
            "female": 0,
            "present": 0,
            "leave": 0,
            "absent": 0,
            "attendance_rate": 0,
            "date": today.isoformat(),
        }

    def finalize_metrics(metrics):
        metrics["attendance_rate"] = (
            round((metrics["present"] / metrics["total"]) * 100, 1)
            if metrics["total"] > 0 else 0
        )
        metrics["date"] = today.isoformat()
        return metrics

    def manual_metrics(category):
        record = InstitutionAcademicData.objects.filter(
            institution=profile,
            category__iexact=category,
            date=today,
        ).first()

        snapshot = StudentAttendanceSnapshot.objects.filter(
            institution=profile, date=today
        ).first()

        # A manual entry made while integration is OFF is authoritative.
        if snapshot and not snapshot.manual_override:
            return finalize_metrics({
                "total": snapshot.total, "male": snapshot.male,
                "female": snapshot.female, "present": snapshot.present,
                "leave": snapshot.leave, "absent": snapshot.absent,
            })

        if record is None:
            if snapshot:
                return finalize_metrics({
                    "total": snapshot.total, "male": snapshot.male,
                    "female": snapshot.female, "present": snapshot.present,
                    "leave": snapshot.leave, "absent": snapshot.absent,
                })
            return empty_metrics()

        return finalize_metrics({
            "total": record.total, "male": record.male,
            "female": record.female, "present": record.present,
            "leave": record.leave, "absent": record.absent,
        })

    def student_metrics():
        if not student_integration_enabled:
            return manual_metrics("Students")

        enrollments = StudentEnrollment.objects.filter(
            institution=profile,
            status="RUNNING",
        ).select_related("student")

        metrics = {
            "total": enrollments.count(),
            "male": 0,
            "female": 0,
            "present": 0,
            "leave": 0,
            "absent": 0,
        }

        for enrollment in enrollments:
            gender = (enrollment.student.gender or "").strip().lower()
            if gender == "male":
                metrics["male"] += 1
            elif gender == "female":
                metrics["female"] += 1

        records = list(
            StudentAttendance.objects.filter(
                enrollment__in=enrollments,
                date=today,
                status__in=["P", "A", "L"],
            )
        )

        for record in records:
            if record.status == "P":
                metrics["present"] += 1
            elif record.status == "L":
                metrics["leave"] += 1
            elif record.status == "A":
                metrics["absent"] += 1

        if not records:
            metrics["absent"] = metrics["total"]

        return finalize_metrics(metrics)

    def staff_metrics(category):
        if not staff_integration_enabled:
            return manual_metrics(category)

        person_type = "TEACHER" if category == "Teachers" else "STAFF"

        services = InstitutionStaffService.objects.filter(
            institution=profile,
            person_type=person_type,
            status="RUNNING",
            is_active=True,
        )

        people = UnclaimedPerson.objects.filter(
            institution=profile,
            person_type=person_type,
            status="RUNNING",
            is_active=True,
        )

        total = services.count() + people.count()

        attendance = InstitutionStaffAttendance.objects.filter(
            date=today,
        ).filter(
            Q(staff_service__in=services)
            | Q(unclaimed_person__in=people)
        )

        present = attendance.filter(status="P").count()
        leave = attendance.filter(status="L").count()

        return finalize_metrics({
            "total": total,
            "male": 0,
            "female": 0,
            "present": present,
            "leave": leave,
            "absent": max(total - present - leave, 0),
        })

    return Response(
        {
            "students": student_metrics(),
            "teachers": staff_metrics("Teachers"),
            "staff": staff_metrics("Staff"),
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET", "POST", "PUT"])
@authentication_classes([JWTAuthentication])
@permission_classes([AllowAny])
def institution_academic_data(request, username=None):
    """
    GET:
        Return academic data for the authenticated institution.
        When student attendance integration is enabled, attendance
        metrics are calculated from StudentAttendance.

    POST:
        When integration is enabled, save only total/male/female.
        When disabled, preserve the existing manual attendance workflow.
    """
    from django.db.models import Q
    from .models import (
        InstitutionAttendanceSettings,
        InstitutionAcademicSession,
        InstitutionStaffAttendance,
        InstitutionStaffService,
        UnclaimedPerson,
        StudentAttendance,
        StudentEnrollment,
        StudentEnrollmentAcademicValue,
        StudentAttendanceSnapshot,
    )

    if username:
        try:
            profile = InstitutionProfile.objects.select_related(
                "identity"
            ).get(
                identity__username=username,
                identity__is_active=True,
                is_active=True,
            )
        except InstitutionProfile.DoesNotExist:
            return Response(
                {"detail": "Institution profile not found."},
                status=404,
            )
    else:
        if not request.user.is_authenticated:
            return Response(
                {"detail": "Authentication required."},
                status=401,
            )
        try:
            profile = InstitutionProfile.objects.get(
                identity=request.user,
                is_active=True,
            )
        except InstitutionProfile.DoesNotExist:
            return Response(
                {"detail": "Institution profile not found."},
                status=404,
            )

    if request.method != "GET":
        if (
            not request.user.is_authenticated
            or request.user.pk != profile.identity_id
        ):
            return Response(
                {"detail": "Only the institution owner can modify academic data."},
                status=403,
            )

    settings_obj, _ = InstitutionAttendanceSettings.objects.get_or_create(
        institution=profile,
    )
    integration_enabled = settings_obj.student_attendance_enabled
    staff_integration_enabled = settings_obj.staff_attendance_enabled

    def attendance_metrics(category, selected_date):
        empty = {
            "male_present": 0,
            "male_leave": 0,
            "female_present": 0,
            "female_leave": 0,
            "present": 0,
            "leave": 0,
            "absent": 0,
            "total": 0,
            "male": 0,
            "female": 0,
        }

        if not integration_enabled:
            return empty

        if category.strip().lower() in {"teachers", "staff"}:
            return None

        # Integration uses every RUNNING enrollment across all sessions.
        enrollments = StudentEnrollment.objects.filter(
            institution=profile,
            status="RUNNING",
        ).select_related("student")

        if category.strip().lower() != "students":
            level_enrollment_ids = StudentEnrollmentAcademicValue.objects.filter(
                academic_level__institution=profile,
                academic_level__name__iexact=category,
            ).values_list("enrollment_id", flat=True)

            enrollments = enrollments.filter(
                Q(class_name__iexact=category)
                | Q(pk__in=level_enrollment_ids)
            )

        records = StudentAttendance.objects.filter(
            enrollment__in=enrollments,
            date=selected_date,
            status__in=["P", "A", "L"],
        ).select_related("enrollment__student")

        metrics = empty.copy()
        metrics["total"] = enrollments.count()
        metrics["male"] = 0
        metrics["female"] = 0

        for enrollment in enrollments:
            gender = (enrollment.student.gender or "").strip().lower()
            if gender == "male":
                metrics["male"] += 1
            elif gender == "female":
                metrics["female"] += 1

        for record in records:
            status_value = record.status
            gender = (record.enrollment.student.gender or "").strip().lower()

            if status_value == "P":
                metrics["present"] += 1
                if gender == "male":
                    metrics["male_present"] += 1
                elif gender == "female":
                    metrics["female_present"] += 1

            elif status_value == "L":
                metrics["leave"] += 1
                if gender == "male":
                    metrics["male_leave"] += 1
                elif gender == "female":
                    metrics["female_leave"] += 1

            elif status_value == "A":
                metrics["absent"] += 1

        return metrics

    def staff_attendance_metrics(category, selected_date):
        if not staff_integration_enabled:
            return None

        normalized_category = category.strip().lower()
        person_type = {
            "teachers": "TEACHER",
            "staff": "STAFF",
        }.get(normalized_category)

        if not person_type:
            return None

        services = InstitutionStaffService.objects.filter(
            institution=profile,
            person_type=person_type,
            status="RUNNING",
            is_active=True,
        )

        people = UnclaimedPerson.objects.filter(
            institution=profile,
            person_type=person_type,
            status="RUNNING",
            is_active=True,
        )

        total = services.count() + people.count()

        attendance = InstitutionStaffAttendance.objects.filter(
            date=selected_date,
        ).filter(
            Q(staff_service__in=services)
            | Q(unclaimed_person__in=people)
        )

        present = attendance.filter(status="P").count()
        leave = attendance.filter(status="L").count()

        return {
            "total": total,
            "male": 0,
            "female": 0,
            "male_present": 0,
            "male_leave": 0,
            "female_present": 0,
            "female_leave": 0,
            "present": present,
            "leave": leave,
            "absent": max(total - present - leave, 0),
        }

    def serialize(item, use_attendance=False):
        result = {
            "id": item.id,
            "date": item.date.isoformat(),
            "category": item.category,
            "total": item.total,
            "male": item.male,
            "female": item.female,
            "male_present": item.male_present,
            "male_leave": item.male_leave,
            "female_present": item.female_present,
            "female_leave": item.female_leave,
            "present": item.present,
            "leave": item.leave,
            "absent": item.absent,
        }

        if use_attendance:
            metrics = attendance_metrics(item.category, item.date)
            if metrics is not None:
                result.update(metrics)

        return result

    if request.method == "GET":
        selected_date = request.query_params.get("date")
        category = request.query_params.get("category")

        queryset = InstitutionAcademicData.objects.filter(
            institution=profile
        )

        if selected_date:
            queryset = queryset.filter(date=selected_date)

        if category:
            queryset = queryset.filter(category=category)

        if integration_enabled and (
            not category or category.strip().lower() == "students"
        ):
            from django.utils import timezone

            # Remove stale manually entered Students rows.
            queryset = queryset.exclude(category__iexact="Students")

            # Include every date with saved attendance, plus today.
            running_enrollments = StudentEnrollment.objects.filter(
                institution=profile,
                status="RUNNING",
            )

            if selected_date:
                from datetime import date as date_type

                try:
                    dynamic_dates = [
                        date_type.fromisoformat(str(selected_date))
                    ]
                except ValueError:
                    return Response(
                        {"detail": "Invalid date format. Use YYYY-MM-DD."},
                        status=400,
                    )
            else:
                attendance_dates = StudentAttendance.objects.filter(
                    enrollment__in=running_enrollments,
                    status__in=["P", "A", "L"],
                ).values_list("date", flat=True).distinct()

                dynamic_dates = sorted(
                    set(attendance_dates) | {timezone.localdate()}
                )

            results = [
                serialize(item, use_attendance=False)
                for item in queryset
            ]

            for attendance_date in dynamic_dates:
                metrics = attendance_metrics("Students", attendance_date)
                results.append({
                    "id": None,
                    "date": attendance_date.isoformat(),
                    "category": "Students",
                    **metrics,
                })

            results.sort(key=lambda item: (item["date"], item["category"]))

        else:
            results = [
                serialize(item, use_attendance=integration_enabled)
                for item in queryset
            ]

            if not integration_enabled and (
                not category or category.strip().lower() == "students"
            ):
                snapshots = StudentAttendanceSnapshot.objects.filter(
                    institution=profile
                )
                if selected_date:
                    snapshots = snapshots.filter(date=selected_date)
                manual_student_dates = {
                    item.date for item in queryset
                    if item.category.strip().lower() == "students"
                }
                for snapshot in snapshots:
                    if snapshot.date in manual_student_dates and snapshot.manual_override:
                        continue
                    if snapshot.date in manual_student_dates and not snapshot.manual_override:
                        results = [
                            item for item in results
                            if not (item.get("category", "").lower() == "students"
                                    and item.get("date") == snapshot.date.isoformat())
                        ]
                    results.append({
                        "id": None, "date": snapshot.date.isoformat(),
                        "category": "Students", "total": snapshot.total,
                        "male": snapshot.male, "female": snapshot.female,
                        "male_present": snapshot.male_present,
                        "male_leave": snapshot.male_leave,
                        "female_present": snapshot.female_present,
                        "female_leave": snapshot.female_leave,
                        "present": snapshot.present, "leave": snapshot.leave,
                        "absent": snapshot.absent, "snapshot": True,
                    })
                results.sort(key=lambda item: (item["date"], item["category"]))

        if staff_integration_enabled:
            staff_categories = {
                "teachers": "Teachers",
                "staff": "Staff",
            }

            if category:
                normalized = category.strip().lower()
                dynamic_categories = (
                    [staff_categories[normalized]]
                    if normalized in staff_categories
                    else []
                )
            else:
                dynamic_categories = ["Teachers", "Staff"]

            if dynamic_categories:
                from datetime import date as date_type
                from django.utils import timezone

                if selected_date:
                    try:
                        dynamic_dates = [
                            date_type.fromisoformat(str(selected_date))
                        ]
                    except ValueError:
                        return Response(
                            {"detail": "Invalid date format. Use YYYY-MM-DD."},
                            status=400,
                        )
                else:
                    dynamic_date_set = {timezone.localdate()}

                    for dynamic_category in dynamic_categories:
                        normalized = dynamic_category.lower()
                        person_type = (
                            "TEACHER" if normalized == "teachers" else "STAFF"
                        )

                        active_services = InstitutionStaffService.objects.filter(
                            institution=profile,
                            person_type=person_type,
                            status="RUNNING",
                            is_active=True,
                        )
                        active_people = UnclaimedPerson.objects.filter(
                            institution=profile,
                            person_type=person_type,
                            status="RUNNING",
                            is_active=True,
                        )

                        attendance_dates = InstitutionStaffAttendance.objects.filter(
                            Q(staff_service__in=active_services)
                            | Q(unclaimed_person__in=active_people)
                        ).values_list("date", flat=True).distinct()

                        dynamic_date_set.update(attendance_dates)

                    dynamic_dates = sorted(dynamic_date_set)

                # Keep stored manual Academic records in the database,
                # but do not mix them into integrated Teacher/Staff results.
                results = [
                    item for item in results
                    if item.get("category", "").strip().lower()
                    not in {"teachers", "staff"}
                ]

                for dynamic_category in dynamic_categories:
                    for attendance_date in dynamic_dates:
                        metrics = staff_attendance_metrics(
                            dynamic_category,
                            attendance_date,
                        )
                        results.append({
                            "id": None,
                            "date": attendance_date.isoformat(),
                            "category": dynamic_category,
                            **metrics,
                        })

                results.sort(
                    key=lambda item: (item["date"], item["category"])
                )

        return Response({
            "results": results,
            "student_attendance_enabled": integration_enabled,
            "staff_attendance_enabled": staff_integration_enabled,
        })

    data = request.data
    selected_date = data.get("date")
    category = data.get("category")

    if selected_date:
        from datetime import date as date_type

        if isinstance(selected_date, str):
            try:
                selected_date = date_type.fromisoformat(selected_date)
            except ValueError:
                return Response(
                    {"detail": "Invalid date format. Use YYYY-MM-DD."},
                    status=400,
                )

    if not selected_date:
        return Response({"detail": "Date is required."}, status=400)

    if not category:
        return Response({"detail": "Category is required."}, status=400)

    if (
        staff_integration_enabled
        and str(category).strip().lower() in {"teachers", "staff"}
    ):
        return Response(
            {
                "detail": (
                    "Manual Academic attendance entry is disabled for "
                    "Teachers and Staff while Staff Attendance Integration is enabled."
                )
            },
            status=400,
        )

    is_staff_category = str(category).strip().lower() in {"teachers", "staff"}
    use_student_integration = integration_enabled and not is_staff_category

    numeric_fields = (
        ["total", "male", "female"]
        if use_student_integration
        else [
            "total",
            "male",
            "female",
            "male_present",
            "male_leave",
            "female_present",
            "female_leave",
        ]
    )

    values = {}

    for field in numeric_fields:
        value = data.get(field)

        if value in [None, ""]:
            return Response(
                {"detail": f"{field} is required."},
                status=400,
            )

        try:
            value = int(value)
        except (TypeError, ValueError):
            return Response(
                {"detail": f"{field} must be an integer."},
                status=400,
            )

        if value < 0:
            return Response(
                {"detail": f"{field} cannot be negative."},
                status=400,
            )

        values[field] = value

    if values["male"] + values["female"] != values["total"]:
        return Response(
            {"detail": "Male + Female must equal Total."},
            status=400,
        )

    if use_student_integration:
        defaults = {
            "total": values["total"],
            "male": values["male"],
            "female": values["female"],
        }
    else:
        if values["male_present"] + values["male_leave"] > values["male"]:
            return Response(
                {
                    "detail":
                        "Male Present + Male Leave cannot exceed Total Male."
                },
                status=400,
            )

        if values["female_present"] + values["female_leave"] > values["female"]:
            return Response(
                {
                    "detail":
                        "Female Present + Female Leave cannot exceed Total Female."
                },
                status=400,
            )

        male_absent = (
            values["male"] - values["male_present"] - values["male_leave"]
        )
        female_absent = (
            values["female"] - values["female_present"] - values["female_leave"]
        )

        values["present"] = values["male_present"] + values["female_present"]
        values["leave"] = values["male_leave"] + values["female_leave"]
        values["absent"] = male_absent + female_absent
        defaults = values

    academic_data, created = InstitutionAcademicData.objects.update_or_create(
        institution=profile,
        date=selected_date,
        category=category,
        defaults=defaults,
    )

    if not integration_enabled and str(category).strip().lower() == "students":
        StudentAttendanceSnapshot.objects.filter(
            institution=profile, date=selected_date
        ).update(manual_override=True)

    result = serialize(
        academic_data,
        use_attendance=integration_enabled,
    )
    result["created"] = created

    return Response(
        result,
        status=201 if created else 200,
    )

@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_attendance_weekly_holidays(request):
    """
    Get or update institution attendance settings.
    Weekday values follow Python convention:
    Monday=0 ... Sunday=6.
    """

    try:
        institution = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    settings_obj, _ = InstitutionAttendanceSettings.objects.get_or_create(
        institution=institution,
    )

    if request.method == "GET":
        weekly_holidays = settings_obj.weekly_holidays
        if not isinstance(weekly_holidays, list):
            weekly_holidays = []

        return Response({
            "weekly_holidays": weekly_holidays,
            "student_attendance_enabled": settings_obj.student_attendance_enabled,
            "staff_attendance_enabled": settings_obj.staff_attendance_enabled,
            "attendance_details_visibility": settings_obj.attendance_details_visibility,
            "default_staff_in_time": (
                settings_obj.default_staff_in_time.strftime("%H:%M")
                if settings_obj.default_staff_in_time
                else None
            ),
        })

    update_fields = []

    if "weekly_holidays" in request.data:
        weekly_holidays = request.data.get("weekly_holidays")

        if not isinstance(weekly_holidays, list):
            return Response(
                {"detail": "weekly_holidays must be a list."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            weekly_holidays = sorted(set(int(day) for day in weekly_holidays))
        except (TypeError, ValueError):
            return Response(
                {"detail": "Weekly holiday values must be integers."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if any(day < 0 or day > 6 for day in weekly_holidays):
            return Response(
                {"detail": "Weekly holiday values must be between 0 and 6."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        settings_obj.weekly_holidays = weekly_holidays
        update_fields.append("weekly_holidays")

    if "student_attendance_enabled" in request.data:
        enabled = request.data.get("student_attendance_enabled")

        if not isinstance(enabled, bool):
            return Response(
                {"detail": "student_attendance_enabled must be a boolean."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if settings_obj.student_attendance_enabled and not enabled:
            from .student_attendance_snapshots import (
                capture_student_attendance_snapshots,
            )
            capture_student_attendance_snapshots(institution)

        settings_obj.student_attendance_enabled = enabled
        update_fields.append("student_attendance_enabled")

    if "staff_attendance_enabled" in request.data:
        enabled = request.data.get("staff_attendance_enabled")

        if not isinstance(enabled, bool):
            return Response(
                {"detail": "staff_attendance_enabled must be a boolean."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        settings_obj.staff_attendance_enabled = enabled
        update_fields.append("staff_attendance_enabled")

    if "attendance_details_visibility" in request.data:
        visibility = request.data.get("attendance_details_visibility")
        allowed_visibility = {
            choice[0]
            for choice in InstitutionAttendanceSettings.ATTENDANCE_DETAILS_VISIBILITY_CHOICES
        }

        if visibility not in allowed_visibility:
            return Response(
                {
                    "detail": (
                        "attendance_details_visibility must be PUBLIC, "
                        "OWNER_ONLY, or ADMIN_ONLY."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        settings_obj.attendance_details_visibility = visibility
        update_fields.append("attendance_details_visibility")

    if "default_staff_in_time" in request.data:
        from datetime import datetime

        raw_time = request.data.get("default_staff_in_time")

        if raw_time in (None, ""):
            settings_obj.default_staff_in_time = None
        else:
            try:
                settings_obj.default_staff_in_time = datetime.strptime(
                    raw_time,
                    "%H:%M",
                ).time()
            except (TypeError, ValueError):
                return Response(
                    {"detail": "default_staff_in_time must use HH:MM format."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        update_fields.append("default_staff_in_time")

    if update_fields:
        settings_obj.save(update_fields=[*update_fields, "updated_at"])

    weekly_holidays = settings_obj.weekly_holidays
    if not isinstance(weekly_holidays, list):
        weekly_holidays = []

    return Response({
        "weekly_holidays": weekly_holidays,
        "student_attendance_enabled": settings_obj.student_attendance_enabled,
        "staff_attendance_enabled": settings_obj.staff_attendance_enabled,
        "attendance_details_visibility": settings_obj.attendance_details_visibility,
        "default_staff_in_time": (
            settings_obj.default_staff_in_time.strftime("%H:%M")
            if settings_obj.default_staff_in_time
            else None
        ),
    })


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_attendance_holidays(request):
    """
    List or create institution holiday date ranges for an academic session.
    """

    from datetime import date, timedelta

    try:
        institution = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        session_id = request.query_params.get("academic_session")

        holidays = InstitutionHoliday.objects.filter(
            institution=institution,
            is_active=True,
        )

        if session_id:
            try:
                holidays = holidays.filter(
                    academic_session_id=int(session_id)
                )
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid academic session."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        holidays = holidays.select_related(
            "academic_session",
        ).order_by("from_date", "id")

        return Response({
            "count": holidays.count(),
            "results": [
                {
                    "id": holiday.id,
                    "academic_session": (
                        holiday.academic_session_id
                    ),
                    "academic_session_name": (
                        holiday.academic_session.name
                        if holiday.academic_session
                        else None
                    ),
                    "from_date": holiday.from_date.isoformat(),
                    "to_date": holiday.to_date.isoformat(),
                    "total_days": holiday.total_days,
                    "name": holiday.name,
                    "is_active": holiday.is_active,
                }
                for holiday in holidays
            ],
        })

    data = request.data

    session_id = data.get("academic_session")
    from_date_raw = data.get("from_date")
    to_date_raw = data.get("to_date")
    name = str(data.get("name") or "").strip()

    if not session_id:
        return Response(
            {"detail": "Academic session is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        session = InstitutionAcademicSession.objects.get(
            id=int(session_id),
            institution=institution,
            is_active=True,
        )
    except (
        TypeError,
        ValueError,
        InstitutionAcademicSession.DoesNotExist,
    ):
        return Response(
            {"detail": "Academic session not found."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not from_date_raw:
        return Response(
            {"detail": "From date is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        from_date = date.fromisoformat(str(from_date_raw))
        to_date = (
            date.fromisoformat(str(to_date_raw))
            if to_date_raw
            else from_date
        )
    except ValueError:
        return Response(
            {"detail": "Invalid holiday date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if from_date > to_date:
        return Response(
            {"detail": "From date cannot be after to date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not name:
        return Response(
            {"detail": "Holiday name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        from_date < session.start_date
        or to_date > session.end_date
    ):
        return Response(
            {
                "detail": (
                    "Holiday dates must be within the academic session."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    existing_exact = InstitutionHoliday.objects.filter(
        institution=institution,
        academic_session=session,
        from_date=from_date,
        to_date=to_date,
    ).first()

    if existing_exact:
        if existing_exact.is_active:
            return Response(
                {
                    "detail": (
                        "This holiday already exists for the selected dates."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing_exact.name = name
        existing_exact.is_active = True
        existing_exact.save(
            update_fields=["name", "is_active", "updated_at"]
        )
        holiday = existing_exact
    else:
        overlapping = InstitutionHoliday.objects.filter(
            institution=institution,
            academic_session=session,
            is_active=True,
            from_date__lte=to_date,
            to_date__gte=from_date,
        ).exists()

        if overlapping:
            return Response(
                {
                    "detail": (
                        "This holiday date range overlaps "
                        "with an existing holiday."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        holiday = InstitutionHoliday.objects.create(
            institution=institution,
            academic_session=session,
            from_date=from_date,
            to_date=to_date,
            name=name,
            is_active=True,
        )


    return Response(
        {
            "id": holiday.id,
            "academic_session": holiday.academic_session_id,
            "academic_session_name": session.name,
            "from_date": holiday.from_date.isoformat(),
            "to_date": holiday.to_date.isoformat(),
            "total_days": holiday.total_days,
            "name": holiday.name,
            "is_active": holiday.is_active,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_attendance_holiday_detail(request, holiday_id):
    """
    Update or soft-delete one institution holiday.
    """

    from datetime import date

    try:
        institution = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        holiday = InstitutionHoliday.objects.get(
            id=holiday_id,
            institution=institution,
            is_active=True,
        )
    except InstitutionHoliday.DoesNotExist:
        return Response(
            {"detail": "Holiday not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        holiday.is_active = False
        holiday.save(update_fields=["is_active", "updated_at"])

        return Response(
            {"detail": "Holiday deleted successfully."},
            status=status.HTTP_200_OK,
        )

    data = request.data

    name = str(
        data.get("name", holiday.name) or ""
    ).strip()

    from_date_raw = data.get(
        "from_date",
        holiday.from_date.isoformat(),
    )
    to_date_raw = data.get(
        "to_date",
        holiday.to_date.isoformat(),
    )

    if not name:
        return Response(
            {"detail": "Holiday name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        from_date = date.fromisoformat(str(from_date_raw))
        to_date = (
            date.fromisoformat(str(to_date_raw))
            if to_date_raw
            else from_date
        )
    except ValueError:
        return Response(
            {"detail": "Invalid holiday date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if from_date > to_date:
        return Response(
            {"detail": "From date cannot be after to date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    session = holiday.academic_session

    if session and (
        from_date < session.start_date
        or to_date > session.end_date
    ):
        return Response(
            {
                "detail": (
                    "Holiday dates must be within the academic session."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    overlapping = (
        InstitutionHoliday.objects.filter(
            institution=institution,
            academic_session=session,
            is_active=True,
            from_date__lte=to_date,
            to_date__gte=from_date,
        )
        .exclude(id=holiday.id)
        .exists()
    )

    if overlapping:
        return Response(
            {
                "detail": (
                    "This holiday date range overlaps "
                    "with an existing holiday."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    holiday.name = name
    holiday.from_date = from_date
    holiday.to_date = to_date
    holiday.save(
        update_fields=[
            "name",
            "from_date",
            "to_date",
            "updated_at",
        ],
    )

    return Response({
        "id": holiday.id,
        "academic_session": holiday.academic_session_id,
        "academic_session_name": (
            session.name if session else None
        ),
        "from_date": holiday.from_date.isoformat(),
        "to_date": holiday.to_date.isoformat(),
        "total_days": holiday.total_days,
        "name": holiday.name,
        "is_active": holiday.is_active,
    })


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_attendance_monthly(request):
    """
    Return monthly student attendance sheet for the authenticated institution.

    H (Holiday) is derived from weekly holidays and specific institution holidays.
    StudentAttendance stores only P/A/L.
    """

    from calendar import monthrange
    from datetime import date, timedelta

    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if institution is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    settings_obj = None
    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()

    can_manage_attendance = (
        is_owner or bool(
            settings_obj and settings_obj.can_manage_attendance
        )
    )

    try:
        year = int(request.query_params.get("year"))
        month = int(request.query_params.get("month"))
    except (TypeError, ValueError):
        today = date.today()
        year = today.year
        month = today.month

    if month < 1 or month > 12:
        return Response(
            {"detail": "Invalid month."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if year < 2000 or year > 2100:
        return Response(
            {"detail": "Invalid year."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    session_id = request.query_params.get("academic_session")
    academic_filters_raw = request.query_params.get("academic_filters")
    academic_filters = {}

    if academic_filters_raw:
        try:
            parsed_filters = json.loads(academic_filters_raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            return Response(
                {"detail": "Invalid academic filters."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(parsed_filters, dict):
            return Response(
                {"detail": "Academic filters must be an object."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        academic_filters = parsed_filters

    enrollments = (
        StudentEnrollment.objects
        .filter(
            institution=institution,
        )
        .select_related(
            "student",
            "academic_session",
            "department",
        )
        .prefetch_related(
            "academic_values__academic_level",
        )
    )

    if not is_owner:
        enrollments = enrollments.filter(
            department=assigned_department,
        )

    running_only = request.query_params.get("running_only") == "1"
    today = date.today()
    if running_only and year == today.year and month == today.month:
        enrollments = enrollments.filter(
            status=StudentEnrollment.STATUS_RUNNING,
        )

    if session_id:
        try:
            enrollments = enrollments.filter(
                academic_session_id=int(session_id)
            )
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid academic session."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    department_id = request.query_params.get("department_id")
    if department_id:
        try:
            department_id = int(department_id)
            if department_id <= 0:
                raise ValueError
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid department."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not is_owner and department_id != assigned_department.id:
            return Response(
                {"detail": "You can only access your assigned department."},
                status=status.HTTP_403_FORBIDDEN,
            )

        enrollments = enrollments.filter(
            department_id=department_id,
            institution__departments__id=department_id,
            institution__departments__is_active=True,
        )

    available_academic_periods = list(
        enrollments.exclude(academic_period="")
        .values_list("academic_period", flat=True)
        .distinct()
        .order_by("academic_period")
    )

    academic_period = str(
        request.query_params.get("academic_period") or ""
    ).strip()

    if academic_period:
        enrollments = enrollments.filter(
            academic_period=academic_period
        )

    global_student_id = str(
        request.query_params.get("global_student_id", "")
    ).strip()

    if global_student_id:
        enrollments = enrollments.filter(
            student__global_student_id=global_student_id
        )

    if academic_filters:
        for level_id, selected_value in academic_filters.items():
            try:
                level_id = int(level_id)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid academic level."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            selected_value = str(selected_value or "").strip()
            if not selected_value or selected_value == "all":
                continue

            level_exists = InstitutionAcademicLevel.objects.filter(
                id=level_id,
                institution=institution,
            ).exists()

            if not level_exists:
                return Response(
                    {"detail": "Academic level not found."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            enrollments = enrollments.filter(
                academic_values__academic_level_id=level_id,
                academic_values__value=selected_value,
            )

    enrollments = enrollments.order_by(
        "roll",
        "student__name",
        "id",
    )

    first_day = date(year, month, 1)
    last_day_number = monthrange(year, month)[1]
    last_day = date(year, month, last_day_number)

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    weekly_holidays = set(
        settings_obj.weekly_holidays
        if settings_obj and isinstance(
            settings_obj.weekly_holidays,
            list,
        )
        else []
    )

    holiday_ranges = InstitutionHoliday.objects.filter(
        institution=institution,
        academic_session_id=int(session_id) if session_id else None,
        from_date__lte=last_day,
        to_date__gte=first_day,
        is_active=True,
    )

    holidays = {}

    for holiday in holiday_ranges:
        current_date = max(holiday.from_date, first_day)
        holiday_end = min(holiday.to_date, last_day)

        while current_date <= holiday_end:
            holidays[current_date] = holiday.name
            current_date += timedelta(days=1)

    attendance_records = StudentAttendance.objects.filter(
        enrollment__in=enrollments,
        date__range=(first_day, last_day),
    ).values(
        "enrollment_id",
        "date",
        "status",
    )

    attendance_map = {
        (
            record["enrollment_id"],
            record["date"],
        ): record["status"]
        for record in attendance_records
    }

    today = date.today()

    dates = []

    for day in range(1, last_day_number + 1):
        current_date = date(year, month, day)

        if current_date in holidays:
            status_code = "H"
            holiday_name = holidays[current_date]
        elif current_date.weekday() in weekly_holidays:
            status_code = "H"
            holiday_name = "Weekly Holiday"
        else:
            status_code = None
            holiday_name = None

        dates.append(
            {
                "date": current_date.isoformat(),
                "day": day,
                "weekday": current_date.strftime("%A"),
                "is_today": current_date == today,
                "is_past": current_date < today,
                "is_future": current_date > today,
                "is_holiday": status_code == "H",
                "holiday_name": holiday_name,
                "default_status": (
                    "H"
                    if status_code == "H"
                    else ("" if current_date > today else "P")
                ),
            }
        )

    students = []

    for enrollment in enrollments:
        daily = {}

        for date_info in dates:
            current_date = date.fromisoformat(
                date_info["date"]
            )

            if date_info["is_holiday"]:
                daily[str(date_info["day"])] = "H"
                continue

            if date_info["is_future"]:
                daily[str(date_info["day"])] = ""
                continue

            saved_status = attendance_map.get(
                (enrollment.id, current_date)
            )

            daily[str(date_info["day"])] = (
                saved_status
                if saved_status
                else "P"
            )

        students.append(
            {
                "enrollment_id": enrollment.id,
                "student_id": enrollment.student_id,
                "global_student_id": (
                    enrollment.student.global_student_id
                ),
                "student_name": enrollment.student.name,
                "gender": enrollment.student.gender,
                "photo": (
                    request.build_absolute_uri(current_photo.photo.url)
                    if (
                        current_photo := next(
                            (
                                photo
                                for photo in enrollment.student.profile_photos.all()
                                if photo.is_current and photo.photo
                            ),
                            None,
                        )
                    )
                    else None
                ),
                "guardian_name": enrollment.student.guardian_name,
                "guardian_relationship": enrollment.student.guardian_relationship,
                "guardian_mobile": enrollment.student.guardian_mobile,
                "guardian_email": enrollment.student.guardian_email,
                "roll": enrollment.roll,
                "class_name": enrollment.class_name,
                "academic_period": enrollment.academic_period,
                "department": (
                    {
                        "id": enrollment.department_id,
                        "name": enrollment.department.name,
                    }
                    if enrollment.department
                    else None
                ),
                "section": enrollment.section,
                "academic_values": [
                    {
                        "id": value.id,
                        "academic_level_id": value.academic_level_id,
                        "type": value.academic_level.level_type,
                        "name": value.academic_level.name,
                        "parent": value.academic_level.parent,
                        "value": value.value,
                    }
                    for value in enrollment.academic_values.all()
                ],
                "academic_session": {
                    "id": enrollment.academic_session_id,
                    "name": enrollment.academic_session.name,
                    "is_current": (
                        enrollment.academic_session.is_current
                    ),
                },
                "attendance": daily,
            }
        )

    return Response(
        {
            "year": year,
            "month": month,
            "days_in_month": last_day_number,
            "today": today.isoformat(),
            "dates": dates,
            "students": students,
            "available_academic_periods": available_academic_periods,
            "can_manage_attendance": can_manage_attendance,
            "count": len(students),
        }
    )

@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_student_attendance_save(request):
    """Save or update student attendance for today only."""
    from datetime import date

    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if institution is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()
        if not settings_obj or not settings_obj.can_manage_attendance:
            return Response(
                {"detail": "You do not have permission to manage attendance."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        attendance_date = date.fromisoformat(
            str(request.data.get("date") or "")
        )
    except (TypeError, ValueError):
        return Response(
            {"detail": "Invalid attendance date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if attendance_date != date.today():
        return Response(
            {"detail": "Only today's attendance can be changed."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        enrollment_id = int(request.data.get("enrollment_id"))
    except (TypeError, ValueError):
        return Response(
            {"detail": "Invalid enrollment ID."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    attendance_status = str(
        request.data.get("status") or ""
    ).strip().upper()

    if attendance_status not in {
        StudentAttendance.STATUS_PRESENT,
        StudentAttendance.STATUS_ABSENT,
        StudentAttendance.STATUS_LEAVE,
    }:
        return Response(
            {"detail": "Attendance status must be P, A, or L."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        enrollment_query = StudentEnrollment.objects.filter(
            id=enrollment_id,
            institution=institution,
        )
        if not is_owner:
            enrollment_query = enrollment_query.filter(
                department=assigned_department,
            )
        enrollment = enrollment_query.get()
    except StudentEnrollment.DoesNotExist:
        return Response(
            {"detail": "Student enrollment not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    weekly_holidays = set(
        settings_obj.weekly_holidays
        if settings_obj
        and isinstance(settings_obj.weekly_holidays, list)
        else []
    )

    if attendance_date.weekday() in weekly_holidays:
        return Response(
            {"detail": "Attendance cannot be recorded on a weekly holiday."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if InstitutionHoliday.objects.filter(
        institution=institution,
        from_date__lte=attendance_date,
        to_date__gte=attendance_date,
        is_active=True,
    ).exists():
        return Response(
            {"detail": "Attendance cannot be recorded on an institution holiday."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    attendance, created = StudentAttendance.objects.update_or_create(
        enrollment=enrollment,
        date=attendance_date,
        defaults={"status": attendance_status},
    )

    return Response(
        {
            "id": attendance.id,
            "enrollment_id": attendance.enrollment_id,
            "date": attendance.date.isoformat(),
            "status": attendance.status,
            "created": created,
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_student_attendance_bulk_save(request):
    """Atomically save today's attendance for running students."""
    from datetime import date

    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if institution is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()
        if not settings_obj or not settings_obj.can_manage_attendance:
            return Response(
                {"detail": "You do not have permission to manage attendance."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        attendance_date = date.fromisoformat(
            str(request.data.get("date") or "")
        )
    except (TypeError, ValueError):
        return Response(
            {"detail": "Invalid attendance date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if attendance_date != date.today():
        return Response(
            {"detail": "Only today's attendance can be saved."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    records = request.data.get("records")
    if not isinstance(records, list) or not records:
        return Response(
            {"detail": "Attendance records are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    allowed_statuses = {
        StudentAttendance.STATUS_PRESENT,
        StudentAttendance.STATUS_ABSENT,
        StudentAttendance.STATUS_LEAVE,
    }
    validated = []
    seen_ids = set()

    for item in records:
        if not isinstance(item, dict):
            return Response(
                {"detail": "Invalid attendance record."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            enrollment_id = int(item.get("enrollment_id"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid enrollment ID."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        attendance_status = str(item.get("status") or "").strip().upper()
        if enrollment_id <= 0 or enrollment_id in seen_ids:
            return Response(
                {"detail": "Invalid or duplicate enrollment ID."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if attendance_status not in allowed_statuses:
            return Response(
                {"detail": "Attendance status must be P, A, or L."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        seen_ids.add(enrollment_id)
        validated.append((enrollment_id, attendance_status))

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()
    weekly_holidays = set(
        settings_obj.weekly_holidays
        if settings_obj
        and isinstance(settings_obj.weekly_holidays, list)
        else []
    )

    if attendance_date.weekday() in weekly_holidays:
        return Response(
            {"detail": "Attendance cannot be recorded on a weekly holiday."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if InstitutionHoliday.objects.filter(
        institution=institution,
        from_date__lte=attendance_date,
        to_date__gte=attendance_date,
        is_active=True,
    ).exists():
        return Response(
            {"detail": "Attendance cannot be recorded on an institution holiday."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    enrollment_query = StudentEnrollment.objects.filter(
        id__in=seen_ids,
        institution=institution,
        status=StudentEnrollment.STATUS_RUNNING,
    )
    if not is_owner:
        enrollment_query = enrollment_query.filter(
            department=assigned_department,
        )

    enrollments = enrollment_query.in_bulk()
    if set(enrollments.keys()) != seen_ids:
        return Response(
            {"detail": "One or more students are outside your permitted running-student scope."},
            status=status.HTTP_404_NOT_FOUND,
        )

    with transaction.atomic():
        for enrollment_id, attendance_status in validated:
            StudentAttendance.objects.update_or_create(
                enrollment=enrollments[enrollment_id],
                date=attendance_date,
                defaults={"status": attendance_status},
            )

    return Response(
        {
            "date": attendance_date.isoformat(),
            "saved_count": len(validated),
            "detail": "Student attendance saved successfully.",
        },
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_staff_attendance_save(request):
    """
    Create or update one daily attendance record for an active running
    teacher or staff member.

    This endpoint is completely separate from student attendance.
    """

    from datetime import date

    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )

    if institution is None:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    target_department = assigned_department

    if is_owner:
        department_id = request.data.get("department_id")
        if department_id not in (None, ""):
            try:
                target_department = institution.departments.get(
                    id=int(department_id),
                    is_active=True,
                )
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid department."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            except Department.DoesNotExist:
                return Response(
                    {"detail": "Department not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

    if not is_owner and not InstitutionDepartmentSettings.objects.filter(
        institution=institution,
        department=assigned_department,
        can_manage_attendance=True,
    ).exists():
        return Response(
            {"detail": "You do not have permission to manage attendance."},
            status=status.HTTP_403_FORBIDDEN,
        )

    from institution.models import UnclaimedPerson

    staff_service_id = request.data.get("staff_service_id")
    unclaimed_person_id = request.data.get("unclaimed_person_id")
    attendance_date_raw = request.data.get("date")
    attendance_status = str(
        request.data.get("status") or ""
    ).strip().upper()

    # Exactly one staff identifier must be supplied.
    has_staff_service = (
        staff_service_id is not None
        and str(staff_service_id).strip() != ""
    )
    has_manual_staff = (
        unclaimed_person_id is not None
        and str(unclaimed_person_id).strip() != ""
    )

    if has_staff_service == has_manual_staff:
        return Response(
            {
                "detail": (
                    "Provide exactly one of staff_service_id "
                    "or unclaimed_person_id."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    staff_service = None
    unclaimed_person = None

    try:
        if has_staff_service:
            staff_service_id = int(staff_service_id)
            staff_service = InstitutionStaffService.objects.get(
                id=staff_service_id,
                institution=institution,
                status=InstitutionStaffService.STATUS_RUNNING,
                is_active=True,
            )
        else:
            unclaimed_person_id = int(unclaimed_person_id)
            unclaimed_person = UnclaimedPerson.objects.get(
                id=unclaimed_person_id,
                institution=institution,
                status=UnclaimedPerson.STATUS_RUNNING,
                is_active=True,
            )
    except (TypeError, ValueError):
        return Response(
            {"detail": "Invalid staff identifier."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except (
        InstitutionStaffService.DoesNotExist,
        UnclaimedPerson.DoesNotExist,
    ):
        return Response(
            {"detail": "Active running staff member not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if target_department is not None:
        staff_department = (
            staff_service.department
            if staff_service is not None
            else unclaimed_person.department
        )
        if staff_department != target_department.name:
            return Response(
                {"detail": "Staff member does not belong to this department."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        attendance_date = date.fromisoformat(
            str(attendance_date_raw)
        )
    except (TypeError, ValueError):
        return Response(
            {"detail": "Invalid attendance date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if attendance_status not in {
        InstitutionStaffAttendance.STATUS_PRESENT,
        InstitutionStaffAttendance.STATUS_ABSENT,
        InstitutionStaffAttendance.STATUS_LEAVE,
    }:
        return Response(
            {"detail": "Attendance status must be P, A, or L."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    weekly_holidays = set(
        settings_obj.weekly_holidays
        if settings_obj
        and isinstance(settings_obj.weekly_holidays, list)
        else []
    )

    if attendance_date.weekday() in weekly_holidays:
        return Response(
            {"detail": "Attendance cannot be recorded on a weekly holiday."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    holiday_exists = InstitutionHoliday.objects.filter(
        institution=institution,
        from_date__lte=attendance_date,
        to_date__gte=attendance_date,
        is_active=True,
    ).exists()

    if holiday_exists:
        return Response(
            {"detail": "Attendance cannot be recorded on an institution holiday."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    attendance_lookup = {
        "staff_service": staff_service,
        "unclaimed_person": unclaimed_person,
        "date": attendance_date,
    }

    check_in_time = (
        timezone.now()
        if attendance_status == InstitutionStaffAttendance.STATUS_PRESENT
        else None
    )

    attendance, created = InstitutionStaffAttendance.objects.update_or_create(
        **attendance_lookup,
        defaults={
            "status": attendance_status,
            "check_in_time": check_in_time,
        },
    )

    return Response(
        {
            "id": attendance.id,
            "staff_service_id": attendance.staff_service_id,
            "unclaimed_person_id": attendance.unclaimed_person_id,
            "date": attendance.date.isoformat(),
            "status": attendance.status,
            "check_in_time": (
                attendance.check_in_time.isoformat()
                if attendance.check_in_time
                else None
            ),
            "created": created,
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_staff_attendance_monthly(request):
    """
    Return monthly attendance for active running teachers and staff.

    This is completely separate from student attendance.

    Staff can come from two independent sources:
    - Deepafy staff: InstitutionStaffService
    - Manual staff: UnclaimedPerson

    No academic session, class, section, or student enrollment data is used.
    """

    from calendar import monthrange
    from datetime import date, timedelta

    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )

    if institution is None:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    target_department = assigned_department

    if is_owner:
        department_id = request.query_params.get("department_id")
        if department_id not in (None, ""):
            try:
                target_department = institution.departments.get(
                    id=int(department_id),
                    is_active=True,
                )
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid department."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            except Department.DoesNotExist:
                return Response(
                    {"detail": "Department not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

    can_manage_attendance = is_owner or (
        InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
            can_manage_attendance=True,
        ).exists()
    )

    sync_staff_retirement_status(institution)

    try:
        year = int(request.query_params.get("year"))
        month = int(request.query_params.get("month"))
    except (TypeError, ValueError):
        today = date.today()
        year = today.year
        month = today.month

    if month < 1 or month > 12:
        return Response(
            {"detail": "Invalid month."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if year < 2000 or year > 2100:
        return Response(
            {"detail": "Invalid year."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    staff_services = list(
        InstitutionStaffService.objects
        .filter(
            institution=institution,
            status=InstitutionStaffService.STATUS_RUNNING,
            is_active=True,
        )
        .select_related("identity")
        .order_by(
            "designation",
            "identity__first_name",
            "identity__last_name",
            "identity_id",
        )
    )

    manual_staff = list(
        UnclaimedPerson.objects
        .filter(
            institution=institution,
            status=UnclaimedPerson.STATUS_RUNNING,
            is_active=True,
        )
        .order_by(
            "designation",
            "full_name",
            "id",
        )
    )

    if target_department is not None:
        staff_services = [
            staff for staff in staff_services
            if staff.department == target_department.name
        ]
        manual_staff = [
            staff for staff in manual_staff
            if staff.department == target_department.name
        ]

    first_day = date(year, month, 1)
    last_day_number = monthrange(year, month)[1]
    last_day = date(year, month, last_day_number)

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    weekly_holidays = set(
        settings_obj.weekly_holidays
        if settings_obj
        and isinstance(settings_obj.weekly_holidays, list)
        else []
    )
    global_staff_in_time = (
        settings_obj.default_staff_in_time
        if settings_obj
        else None
    )

    department_staff_times = {
        item.department.name: (item.staff_in_time or global_staff_in_time)
        for item in InstitutionDepartmentSettings.objects.filter(
            institution=institution,
        ).select_related("department")
    }

    def get_effective_staff_in_time(department_name):
        configured_time = (
            department_staff_times.get(department_name)
            or global_staff_in_time
        )
        return configured_time.strftime("%H:%M") if configured_time else None

    holiday_ranges = InstitutionHoliday.objects.filter(
        institution=institution,
        from_date__lte=last_day,
        to_date__gte=first_day,
        is_active=True,
    )

    holidays = {}

    for holiday in holiday_ranges:
        current_date = max(holiday.from_date, first_day)
        holiday_end = min(holiday.to_date, last_day)

        while current_date <= holiday_end:
            holidays[current_date] = holiday.name
            current_date += timedelta(days=1)

    attendance_records = (
        InstitutionStaffAttendance.objects
        .filter(date__range=(first_day, last_day))
        .filter(
            Q(staff_service__in=staff_services)
            | Q(unclaimed_person__in=manual_staff)
        )
        .values(
            "staff_service_id",
            "unclaimed_person_id",
            "date",
            "status",
            "check_in_time",
        )
    )

    attendance_map = {}
    attendance_time_map = {}

    for record in attendance_records:
        if record["staff_service_id"] is not None:
            attendance_map[
                (
                    "deepafy",
                    record["staff_service_id"],
                    record["date"],
                )
            ] = record["status"]
            if record["check_in_time"]:
                attendance_time_map[
                    ("deepafy", record["staff_service_id"], record["date"])
                ] = timezone.localtime(record["check_in_time"]).strftime("%I:%M %p")

        if record["unclaimed_person_id"] is not None:
            attendance_map[
                (
                    "manual",
                    record["unclaimed_person_id"],
                    record["date"],
                )
            ] = record["status"]
            if record["check_in_time"]:
                attendance_time_map[
                    ("manual", record["unclaimed_person_id"], record["date"])
                ] = timezone.localtime(record["check_in_time"]).strftime("%I:%M %p")

    today = timezone.localdate()
    dates = []

    for day in range(1, last_day_number + 1):
        current_date = date(year, month, day)

        if current_date in holidays:
            status_code = "H"
            holiday_name = holidays[current_date]
        elif current_date.weekday() in weekly_holidays:
            status_code = "H"
            holiday_name = "Weekly Holiday"
        else:
            status_code = None
            holiday_name = None

        dates.append(
            {
                "date": current_date.isoformat(),
                "day": day,
                "weekday": current_date.strftime("%A"),
                "is_today": current_date == today,
                "is_past": current_date < today,
                "is_future": current_date > today,
                "is_holiday": status_code == "H",
                "holiday_name": holiday_name,
                "default_status": status_code,
            }
        )

    teachers_staff = []

    for service in staff_services:
        daily = {}
        daily_times = {}

        for date_info in dates:
            current_date = date.fromisoformat(
                date_info["date"]
            )

            if date_info["is_holiday"]:
                daily[str(date_info["day"])] = "H"
                continue

            saved_status = attendance_map.get(
                ("deepafy", service.id, current_date)
            )

            daily[str(date_info["day"])] = saved_status
            daily_times[str(date_info["day"])] = attendance_time_map.get(
                ("deepafy", service.id, current_date)
            )

        teachers_staff.append(
            {
                "staff_source": "deepafy",
                "staff_service_id": service.id,
                "unclaimed_person_id": None,
                "identity_id": service.identity_id,
                "name": (
                    f"{service.identity.first_name or ''} "
                    f"{service.identity.last_name or ''}"
                ).strip() or service.identity.username,
                "username": service.identity.username,
                "designation": service.designation,
                "department": service.department,
                "effective_staff_in_time": get_effective_staff_in_time(service.department),
                "attendance": daily,
                "check_in_times": daily_times,
            }
        )

    for person in manual_staff:
        daily = {}
        daily_times = {}

        for date_info in dates:
            current_date = date.fromisoformat(
                date_info["date"]
            )

            if date_info["is_holiday"]:
                daily[str(date_info["day"])] = "H"
                continue

            saved_status = attendance_map.get(
                ("manual", person.id, current_date)
            )

            daily[str(date_info["day"])] = saved_status
            daily_times[str(date_info["day"])] = attendance_time_map.get(
                ("manual", person.id, current_date)
            )

        teachers_staff.append(
            {
                "staff_source": "manual",
                "staff_service_id": None,
                "unclaimed_person_id": person.id,
                "identity_id": None,
                "name": person.full_name,
                "username": None,
                "designation": person.designation,
                "department": person.department,
                "effective_staff_in_time": get_effective_staff_in_time(person.department),
                "attendance": daily,
                "check_in_times": daily_times,
            }
        )

    teachers_staff.sort(
        key=lambda staff: (
            (staff["designation"] or "").lower(),
            (staff["name"] or "").lower(),
        )
    )

    return Response(
        {
            "year": year,
            "month": month,
            "days_in_month": last_day_number,
            "today": today.isoformat(),
            "dates": dates,
            "teachers_staff": teachers_staff,
            "count": len(teachers_staff),
            "can_manage_attendance": can_manage_attendance,
        }
    )



@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_class_student_roster(request):
    """List existing running students by academic session and level."""
    institution, assigned_department, is_owner = get_institution_department_access(request)
    if institution is None:
        return Response(
            {"detail": "Institution or department-admin access not found."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()
        if not (settings_obj and settings_obj.can_manage_marks):
            return Response(
                {"detail": "You do not have permission to view student marks."},
                status=status.HTTP_403_FORBIDDEN,
            )

    session_id = request.query_params.get("academic_session_id")
    level_id = request.query_params.get("academic_level_id")
    department_id = request.query_params.get("department_id")
    academic_period = request.query_params.get("academic_period")

    if not is_owner:
        if department_id not in (None, "") and str(department_id) != str(assigned_department.id):
            return Response(
                {"detail": "You can only access your assigned department."},
                status=status.HTTP_403_FORBIDDEN,
            )
        department_id = str(assigned_department.id)

    if not session_id or not level_id:
        return Response(
            {"detail": "academic_session_id and academic_level_id are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        session = InstitutionAcademicSession.objects.get(
            id=session_id,
            institution=institution,
            is_active=True,
        )
        level = InstitutionAcademicLevel.objects.get(
            id=level_id,
            institution=institution,
        )
    except (
        InstitutionAcademicSession.DoesNotExist,
        InstitutionAcademicLevel.DoesNotExist,
        ValueError,
        TypeError,
    ):
        return Response(
            {"detail": "Academic session or level not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    enrollments = StudentEnrollment.objects.filter(
        institution=institution,
        academic_session=session,
        status=StudentEnrollment.STATUS_RUNNING,
    ).select_related("student")

    if academic_period:
        enrollments = enrollments.filter(academic_period=academic_period)

    if department_id:
        try:
            department_id = int(department_id)
        except (TypeError, ValueError):
            return Response(
                {"detail": "department_id must be a valid integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        enrollments = enrollments.filter(department_id=department_id)

    dynamic_ids = StudentEnrollmentAcademicValue.objects.filter(
        academic_level=level,
        value__iexact=level.name,
        enrollment__in=enrollments,
    ).values_list("enrollment_id", flat=True)

    enrollments = enrollments.filter(
        Q(id__in=dynamic_ids) | Q(class_name__iexact=level.name)
    ).order_by("roll", "student__name", "id")

    return Response({
        "count": enrollments.count(),
        "results": [
            {
                "enrollment_id": e.id,
                "student_id": e.student_id,
                "student_name": e.student.name,
                "global_student_id": e.student.global_student_id,
            }
            for e in enrollments
        ],
    })


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_class_subjects(request):
    """List or save subjects and marks for an institution's academic level."""
    institution, assigned_department, is_owner = get_institution_department_access(request)
    if institution is None:
        return Response(
            {"detail": "Institution or department-admin access not found."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()

        if request.method == "GET":
            has_permission = settings_obj and (
                settings_obj.can_manage_subjects or settings_obj.can_manage_marks
            )
        else:
            has_permission = settings_obj and settings_obj.can_manage_subjects

        if not has_permission:
            return Response(
                {"detail": "You do not have permission to access or manage subjects."},
                status=status.HTTP_403_FORBIDDEN,
            )

    if request.method == "GET":
        level_id = request.query_params.get("academic_level_id")
        if not level_id:
            return Response(
                {"detail": "academic_level_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            level = InstitutionAcademicLevel.objects.get(
                id=level_id,
                institution=institution,
            )
        except (InstitutionAcademicLevel.DoesNotExist, ValueError, TypeError):
            return Response(
                {"detail": "Academic level not found for this institution."},
                status=status.HTTP_404_NOT_FOUND,
            )

        academic_period = request.query_params.get("academic_period", "")
        department_id = request.query_params.get("department_id")

        if not is_owner:
            if department_id not in (None, ""):
                try:
                    requested_department_id = int(department_id)
                except (TypeError, ValueError):
                    return Response(
                        {"detail": "department_id must be a valid integer."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if requested_department_id != assigned_department.id:
                    return Response(
                        {"detail": "You can only access your assigned department."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
            department_id = str(assigned_department.id)

        assignments = InstitutionClassSubject.objects.filter(
            institution=institution,
            academic_level=level,
            academic_period=academic_period,
            is_active=True,
            subject__is_active=True,
        )
        if department_id:
            try:
                department_id = int(department_id)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "department_id must be a valid integer."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not institution.departments.filter(id=department_id, is_active=True).exists():
                return Response(
                    {"detail": "Select a department assigned to this institution."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            assignments = assignments.filter(department_id=department_id)
        else:
            assignments = assignments.filter(department__isnull=True)

        assignments = assignments.select_related("academic_level", "subject", "department")

        return Response({
            "count": assignments.count(),
            "results": [
                {
                    "id": item.id,
                    "academic_level_id": item.academic_level_id,
                    "academic_level": item.academic_level.name,
                    "academic_period": item.academic_period,
                    "department_id": item.department_id,
                    "department": item.department.name if item.department_id else None,
                    "subject_id": item.subject_id,
                    "subject": item.subject.name,
                    "code": item.subject.code,
                    "full_marks": item.full_marks,
                    "pass_mark": item.pass_mark,
                }
                for item in assignments
            ],
        })

    level_id = request.data.get("academic_level_id")
    academic_period = str(request.data.get("academic_period") or "").strip()
    department_id = request.data.get("department_id")

    if not is_owner:
        if department_id in (None, ""):
            return Response(
                {"detail": "Department ID is required for department admins."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            requested_department_id = int(department_id)
        except (TypeError, ValueError):
            return Response(
                {"detail": "department_id must be a valid integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if requested_department_id != assigned_department.id:
            return Response(
                {"detail": "You can only manage your assigned department."},
                status=status.HTTP_403_FORBIDDEN,
            )
        department_id = assigned_department.id

    department = None
    if department_id not in (None, ""):
        try:
            department_id = int(department_id)
        except (TypeError, ValueError):
            return Response(
                {"detail": "department_id must be a valid integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        department = institution.departments.filter(
            id=department_id,
            is_active=True,
        ).first()
        if department is None:
            return Response(
                {"detail": "Select a department assigned to this institution."},
                status=status.HTTP_400_BAD_REQUEST,
            )
    if (
        is_owner
        and department is None
        and institution.departments.filter(is_active=True).exists()
    ):
        return Response(
            {"detail": "Select a department assigned to this institution."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    items = request.data.get("subjects")

    # Batch mode: {"academic_level_id": 1, "subjects": [
    #   {"subject_id": 2, "full_marks": 100, "pass_mark": 33}
    # ]}
    if items is not None:
        if not level_id or not isinstance(items, list) or not items:
            return Response(
                {"detail": "academic_level_id and a non-empty subjects list are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            level = InstitutionAcademicLevel.objects.get(
                id=level_id,
                institution=institution,
            )
        except (InstitutionAcademicLevel.DoesNotExist, ValueError, TypeError):
            return Response(
                {"detail": "Academic level not found for this institution."},
                status=status.HTTP_404_NOT_FOUND,
            )

        seen_subject_ids = set()
        validated_items = []

        for item in items:
            if not isinstance(item, dict):
                return Response(
                    {"detail": "Each subject entry must be an object."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            subject_id = item.get("subject_id")
            try:
                subject_id = int(subject_id)
                full_marks = int(item.get("full_marks", 100))
                pass_mark = int(item.get("pass_mark", 33))
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Subject ID and marks must be valid integers."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if subject_id in seen_subject_ids:
                return Response(
                    {"detail": f"Duplicate subject ID: {subject_id}."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            seen_subject_ids.add(subject_id)

            if full_marks <= 0 or pass_mark < 0 or pass_mark > full_marks:
                return Response(
                    {"detail": "Full marks must be positive and pass mark must be between 0 and full marks."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                subject = Subject.objects.get(id=subject_id, is_active=True)
            except Subject.DoesNotExist:
                return Response(
                    {"detail": f"Active central subject {subject_id} not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if (
                (department is not None and subject.department_id != department.id)
                or (department is None and subject.department_id is not None)
            ):
                return Response(
                    {"detail": "This subject does not belong to the selected department."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            validated_items.append((subject, full_marks, pass_mark))

        saved = []
        with transaction.atomic():
            for subject, full_marks, pass_mark in validated_items:
                assignment, created = InstitutionClassSubject.objects.get_or_create(
                    institution=institution,
                    academic_level=level,
                    department=department,
                    academic_period=academic_period,
                    subject=subject,
                    defaults={
                        "is_active": True,
                        "full_marks": full_marks,
                        "pass_mark": pass_mark,
                    },
                )

                fields_to_update = []
                if not assignment.is_active:
                    assignment.is_active = True
                    fields_to_update.append("is_active")
                if assignment.full_marks != full_marks:
                    assignment.full_marks = full_marks
                    fields_to_update.append("full_marks")
                if assignment.pass_mark != pass_mark:
                    assignment.pass_mark = pass_mark
                    fields_to_update.append("pass_mark")
                if fields_to_update:
                    assignment.save(update_fields=fields_to_update)

                saved.append({
                    "id": assignment.id,
                    "academic_level_id": level.id,
                    "academic_level": level.name,
                    "academic_period": assignment.academic_period,
                    "department_id": assignment.department_id,
                    "department": assignment.department.name if assignment.department_id else None,
                    "subject_id": subject.id,
                    "subject": subject.name,
                    "code": subject.code,
                    "full_marks": assignment.full_marks,
                    "pass_mark": assignment.pass_mark,
                    "created": created,
                })

        return Response(
            {"count": len(saved), "results": saved},
            status=status.HTTP_200_OK,
        )

    # Backward-compatible single-subject mode.
    subject_id = request.data.get("subject_id")
    if not level_id or not subject_id:
        return Response(
            {"detail": "academic_level_id and subject_id are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        level = InstitutionAcademicLevel.objects.get(
            id=level_id,
            institution=institution,
        )
    except (InstitutionAcademicLevel.DoesNotExist, ValueError, TypeError):
        return Response(
            {"detail": "Academic level not found for this institution."},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        subject = Subject.objects.get(id=subject_id, is_active=True)
    except (Subject.DoesNotExist, ValueError, TypeError):
        return Response(
            {"detail": "Active central subject not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if (
        (department is not None and subject.department_id != department.id)
        or (department is None and subject.department_id is not None)
    ):
        return Response(
            {"detail": "This subject does not belong to the selected department."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        full_marks = int(request.data.get("full_marks", 100))
        pass_mark = int(request.data.get("pass_mark", 33))
    except (TypeError, ValueError):
        return Response(
            {"detail": "Marks must be valid integers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if full_marks <= 0 or pass_mark < 0 or pass_mark > full_marks:
        return Response(
            {"detail": "Full marks must be positive and pass mark must be between 0 and full marks."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    assignment, created = InstitutionClassSubject.objects.get_or_create(
        institution=institution,
        academic_level=level,
        department=department,
        academic_period=academic_period,
        subject=subject,
        defaults={
            "is_active": True,
            "full_marks": full_marks,
            "pass_mark": pass_mark,
        },
    )

    update_fields = []
    if not assignment.is_active:
        assignment.is_active = True
        update_fields.append("is_active")
    if assignment.full_marks != full_marks:
        assignment.full_marks = full_marks
        update_fields.append("full_marks")
    if assignment.pass_mark != pass_mark:
        assignment.pass_mark = pass_mark
        update_fields.append("pass_mark")
    if update_fields:
        assignment.save(update_fields=update_fields)

    return Response(
        {
            "id": assignment.id,
            "academic_level_id": level.id,
            "academic_level": level.name,
            "academic_period": assignment.academic_period,
            "department_id": assignment.department_id,
            "department": assignment.department.name if assignment.department_id else None,
            "subject_id": subject.id,
            "subject": subject.name,
            "code": subject.code,
            "full_marks": assignment.full_marks,
            "pass_mark": assignment.pass_mark,
            "created": created,
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_class_subject_detail(request, assignment_id):
    """Deactivate a subject assignment owned by the authenticated institution."""
    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if institution is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()
        if not settings_obj or not settings_obj.can_manage_subjects:
            return Response(
                {"detail": "You do not have permission to manage subjects."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        assignment_query = InstitutionClassSubject.objects.filter(
            id=assignment_id,
            institution=institution,
        )
        if not is_owner:
            assignment_query = assignment_query.filter(
                department=assigned_department,
            )
        assignment = assignment_query.get()
    except InstitutionClassSubject.DoesNotExist:
        return Response(
            {"detail": "Subject assignment not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    assignment.is_active = False
    assignment.save(update_fields=["is_active"])
    return Response(status=status.HTTP_204_NO_CONTENT)



@api_view(["GET", "POST", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([AllowAny])
def institution_exam_types(request):
    """List central exam types and manage owner/department selections."""

    user = getattr(request, "user", None)
    institution = None
    assigned_department = None
    is_owner = False

    if user and user.is_authenticated:
        institution, assigned_department, is_owner = (
            get_institution_department_access(request)
        )
        if institution is None:
            return Response(
                {"detail": "Institution profile not found or access denied."},
                status=status.HTTP_403_FORBIDDEN,
            )

    if request.method == "GET":
        queryset = CentralExamType.objects.filter(is_active=True)
        search = request.query_params.get("q", "").strip()
        if search:
            queryset = queryset.filter(name__icontains=search)

        results = list(queryset.order_by("name").values("id", "name")[:50])
        selected_ids = set()

        if institution:
            selected_ids = set(
                InstitutionExamTypeSelection.objects.filter(
                    institution=institution,
                    department=assigned_department,
                    exam_type_id__in=[item["id"] for item in results],
                ).values_list("exam_type_id", flat=True)
            )

            if not is_owner and not selected_ids:
                department_settings = InstitutionDepartmentSettings.objects.filter(
                    institution=institution,
                    department=assigned_department,
                ).first()

                if not (
                    department_settings
                    and department_settings.can_manage_exam_types
                ):
                    selected_ids = set(
                        InstitutionExamTypeSelection.objects.filter(
                            institution=institution,
                            department__isnull=True,
                            exam_type_id__in=[item["id"] for item in results],
                        ).values_list("exam_type_id", flat=True)
                    )

        for item in results:
            item["selected"] = item["id"] in selected_ids

        return Response({"count": len(results), "results": results})

    is_deepafy_admin = IsDeepafyAdmin().has_permission(request, None)

    if not (is_deepafy_admin or institution):
        return Response(
            {"detail": "Only an institution owner, assigned Department Admin, or Deepafy admin can manage exam types."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner and not is_deepafy_admin:
        if institution is None or assigned_department is None:
            return Response(
                {"detail": "Institution owner or assigned Department Admin access is required."},
                status=status.HTTP_403_FORBIDDEN,
            )

        department_settings = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()

        if not department_settings or not department_settings.can_manage_exam_types:
            return Response(
                {"detail": "You do not have permission to manage exam types for this department."},
                status=status.HTTP_403_FORBIDDEN,
            )

    if request.method == "DELETE":
        if not institution:
            return Response(
                {"detail": "An active institution profile is required to remove a selection."},
                status=status.HTTP_403_FORBIDDEN,
            )

        exam_type_id = (
            request.query_params.get("exam_type_id")
            or request.query_params.get("id")
        )
        if not exam_type_id:
            return Response(
                {"detail": "exam_type_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        deleted, _ = InstitutionExamTypeSelection.objects.filter(
            institution=institution,
            department=assigned_department,
            exam_type_id=exam_type_id,
        ).delete()

        return Response({
            "removed": bool(deleted),
            "exam_type_id": exam_type_id,
        })

    # POST with exam_type_id selects an existing shared central type.
    exam_type_id = request.data.get("exam_type_id") or request.data.get("id")
    if exam_type_id:
        if not institution:
            return Response(
                {"detail": "An active institution profile is required to save a selection."},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            exam_type = CentralExamType.objects.get(
                pk=exam_type_id,
                is_active=True,
            )
        except (CentralExamType.DoesNotExist, ValueError, TypeError):
            return Response(
                {"detail": "Exam type not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        selection, created = InstitutionExamTypeSelection.objects.get_or_create(
            institution=institution,
            department=assigned_department,
            exam_type=exam_type,
        )
        return Response(
            {
                "id": exam_type.id,
                "name": exam_type.name,
                "selected": True,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    name = request.data.get("name", "")
    if not isinstance(name, str):
        return Response(
            {"detail": "Exam type name must be text."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    name = name.strip()

    if not name:
        return Response(
            {"detail": "Exam type name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if len(name) > 100:
        return Response(
            {"detail": "Exam type name cannot exceed 100 characters."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        with transaction.atomic():
            exam_type = CentralExamType.objects.filter(name__iexact=name).first()
            created = False

            if exam_type is None:
                exam_type = CentralExamType.objects.create(name=name)
                created = True

            if institution:
                InstitutionExamTypeSelection.objects.get_or_create(
                    institution=institution,
                    department=assigned_department if not is_owner else None,
                    exam_type=exam_type,
                )

    except IntegrityError:
        exam_type = CentralExamType.objects.filter(name__iexact=name).first()
        if exam_type is None:
            raise
        if institution:
            InstitutionExamTypeSelection.objects.get_or_create(
                institution=institution,
                department=assigned_department if not is_owner else None,
                exam_type=exam_type,
            )

    result = {
        "id": exam_type.id,
        "name": exam_type.name,
        "selected": bool(institution),
    }
    if created:
        return Response(result, status=status.HTTP_201_CREATED)
    return Response(result, status=status.HTTP_200_OK)


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_exams(request):
    """List or create examinations for the authenticated institution."""
    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )

    if institution is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner and request.method != "GET":
        return Response(
            {
                "detail": (
                    "Department Admin can only manage existing exams' "
                    "marks and results."
                )
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    if request.method == "GET":
        session_id = request.query_params.get("academic_session_id")
        level_id = request.query_params.get("academic_level_id")
        academic_period = str(
            request.query_params.get("academic_period") or ""
        ).strip()

        department_settings = None
        can_manage_department_types = False

        if not is_owner:
            department_settings = InstitutionDepartmentSettings.objects.filter(
                institution=institution,
                department=assigned_department,
            ).first()
            can_manage_department_types = bool(
                department_settings and department_settings.can_manage_exam_types
            )

        owner_grade_scale_scope = {
            "institution": institution,
            "department": None,
            "is_active": True,
        }
        owner_grade_scale = InstitutionGradeScale.objects.filter(
            **owner_grade_scale_scope, is_default=True
        ).first()
        if owner_grade_scale is None:
            owner_grade_scale = InstitutionGradeScale.objects.filter(
                **owner_grade_scale_scope
            ).order_by("id").first()

        department_grade_scale_scope = {
            "institution": institution,
            "department": assigned_department,
            "is_active": True,
        }
        department_grade_scale = InstitutionGradeScale.objects.filter(
            **department_grade_scale_scope, is_default=True
        ).first()
        if department_grade_scale is None:
            department_grade_scale = InstitutionGradeScale.objects.filter(
                **department_grade_scale_scope
            ).order_by("id").first()
        if department_grade_scale is None:
            department_grade_scale = owner_grade_scale

        shared_types = CentralExamType.objects.filter(
            is_active=True,
            institution_selections__institution=institution,
            institution_selections__department=None,
        ).distinct()
        shared_type_ids = list(shared_types.values_list("id", flat=True))

        if session_id and level_id:
            for exam_type in shared_types:
                exam, created = InstitutionExam.objects.get_or_create(
                    institution=institution,
                    department=None,
                    academic_session_id=session_id,
                    academic_level_id=level_id,
                    academic_period=academic_period,
                    name=exam_type.name,
                    defaults={
                        "category": "INTERNAL",
                        "exam_type": exam_type.name,
                        "central_exam_type": exam_type,
                        "grade_scale": owner_grade_scale,
                    },
                )
                updates = []
                if (
                    not exam.is_published
                    and not exam.has_been_published
                    and exam.grade_scale_id != (owner_grade_scale.id if owner_grade_scale else None)
                ):
                    exam.grade_scale = owner_grade_scale
                    updates.append("grade_scale")
                if exam.central_exam_type_id is None:
                    exam.central_exam_type = exam_type
                    exam.exam_type = exam_type.name
                    updates.extend(["central_exam_type", "exam_type"])
                if updates:
                    exam.save(update_fields=list(dict.fromkeys(updates + ["updated_at"])))

        department_types = CentralExamType.objects.none()
        if not is_owner and can_manage_department_types:
            department_types = CentralExamType.objects.filter(
                is_active=True,
                institution_selections__institution=institution,
                institution_selections__department=assigned_department,
            ).exclude(id__in=shared_type_ids).distinct()

            if session_id and level_id:
                for exam_type in department_types:
                    exam, created = InstitutionExam.objects.get_or_create(
                        institution=institution,
                        department=assigned_department,
                        academic_session_id=session_id,
                        academic_level_id=level_id,
                        academic_period=academic_period,
                        name=exam_type.name,
                        defaults={
                            "category": "INTERNAL",
                            "exam_type": exam_type.name,
                            "central_exam_type": exam_type,
                            "grade_scale": department_grade_scale,
                        },
                    )
                    updates = []
                    if (
                        not exam.is_published
                        and not exam.has_been_published
                        and exam.grade_scale_id != (department_grade_scale.id if department_grade_scale else None)
                    ):
                        exam.grade_scale = department_grade_scale
                        updates.append("grade_scale")
                    if exam.central_exam_type_id is None:
                        exam.central_exam_type = exam_type
                        exam.exam_type = exam_type.name
                        updates.extend(["central_exam_type", "exam_type"])
                    if updates:
                        exam.save(update_fields=list(dict.fromkeys(updates + ["updated_at"])))

        exams = InstitutionExam.objects.filter(
            institution=institution,
        ).select_related(
            "academic_session",
            "academic_level",
            "grade_scale",
            "central_exam_type",
        )

        if is_owner:
            selected_exam_type_ids = shared_type_ids
            exams = exams.filter(department__isnull=True)
        elif can_manage_department_types:
            department_type_ids = list(department_types.values_list("id", flat=True))
            selected_exam_type_ids = shared_type_ids + department_type_ids
            exams = (
                exams.filter(department__isnull=True)
                | exams.filter(department=assigned_department)
            )
        else:
            selected_exam_type_ids = shared_type_ids
            exams = exams.filter(department__isnull=True)

        exams = exams.filter(
            central_exam_type_id__in=selected_exam_type_ids,
        )

        session_id = request.query_params.get("academic_session_id")
        level_id = request.query_params.get("academic_level_id")
        academic_period = str(
            request.query_params.get("academic_period") or ""
        ).strip()

        if session_id:
            exams = exams.filter(academic_session_id=session_id)
        if level_id:
            exams = exams.filter(academic_level_id=level_id)
        if academic_period:
            exams = exams.filter(academic_period=academic_period)

        return Response({
            "count": exams.count(),
            "results": [
                {
                    "id": exam.id,
                    "name": exam.name,
                    "academic_period": exam.academic_period,
                    "category": exam.category,
                    "exam_type": (
                        exam.central_exam_type.name
                        if exam.central_exam_type_id
                        else exam.exam_type
                    ),
                    "exam_type_id": exam.central_exam_type_id,
                    "exam_date": (
                        exam.exam_date.isoformat()
                        if exam.exam_date else None
                    ),
                    "academic_session_id": exam.academic_session_id,
                    "academic_session": exam.academic_session.name,
                    "academic_level_id": exam.academic_level_id,
                    "academic_level": exam.academic_level.name,
                    "grade_scale_id": exam.grade_scale_id,
                    "grade_scale": (
                        exam.grade_scale.name if exam.grade_scale else None
                    ),
                    "full_marks": str(exam.full_marks),
                    "pass_mark": str(exam.pass_mark),
                    "is_published": exam.is_published,
                    "has_been_published": exam.has_been_published,
                }
                for exam in exams
            ],
        })

    data = request.data
    name = str(data.get("name") or "").strip()
    exam_type_id = data.get("exam_type_id")
    exam_type = str(data.get("exam_type") or "").strip()
    category = str(data.get("category") or "INTERNAL").strip()
    academic_period = str(data.get("academic_period") or "").strip()

    central_exam_type = None
    if exam_type_id not in (None, ""):
        try:
            central_exam_type = CentralExamType.objects.get(
                id=exam_type_id,
                is_active=True,
            )
        except (CentralExamType.DoesNotExist, ValueError, TypeError):
            return Response(
                {"detail": "exam_type_id must reference an active exam type."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        exam_type = central_exam_type.name

    if academic_period:
        period_settings = InstitutionResultPeriodSettings.objects.filter(
            institution=institution,
            department=None,
        ).first()
        enabled_periods = set(
            (period_settings.years or []) + (period_settings.semesters or [])
        ) if period_settings else set()
        if academic_period not in enabled_periods:
            return Response(
                {"detail": "academic_period must be enabled in Result Period Settings."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    if not name or not exam_type:
        return Response(
            {"detail": "name and either exam_type_id or exam_type are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    valid_categories = {
        choice[0]
        for choice in InstitutionExam.CATEGORY_CHOICES
    }
    if category not in valid_categories:
        return Response(
            {"detail": "Invalid exam category."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        session = InstitutionAcademicSession.objects.get(
            id=data.get("academic_session_id"),
            institution=institution,
            is_active=True,
        )
        level = InstitutionAcademicLevel.objects.get(
            id=data.get("academic_level_id"),
            institution=institution,
        )
    except (
        InstitutionAcademicSession.DoesNotExist,
        InstitutionAcademicLevel.DoesNotExist,
        ValueError,
        TypeError,
    ):
        return Response(
            {"detail": "Valid academic_session_id and academic_level_id are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        from decimal import Decimal, InvalidOperation

        full_marks = Decimal(str(data.get("full_marks", "100")))
        pass_mark = Decimal(str(data.get("pass_mark", "33")))
    except (InvalidOperation, TypeError, ValueError):
        return Response(
            {"detail": "full_marks and pass_mark must be valid numbers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        not full_marks.is_finite()
        or not pass_mark.is_finite()
        or full_marks <= 0
        or pass_mark < 0
        or pass_mark > full_marks
    ):
        return Response(
            {"detail": "Require full_marks > 0 and 0 <= pass_mark <= full_marks."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    grade_scale_id = data.get("grade_scale_id")
    grade_scale = None

    if grade_scale_id not in (None, ""):
        try:
            grade_scale = InstitutionGradeScale.objects.get(
                id=grade_scale_id,
                institution=institution,
                department=None,
                is_active=True,
            )
        except (
            InstitutionGradeScale.DoesNotExist,
            ValueError,
            TypeError,
        ):
            return Response(
                {
                    "detail": (
                        "grade_scale_id must reference an active "
                        "grade scale belonging to this institution."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

    exam_date = data.get("exam_date") or None
    if exam_date:
        from datetime import date
        try:
            exam_date = date.fromisoformat(str(exam_date))
        except ValueError:
            return Response(
                {"detail": "exam_date must use YYYY-MM-DD format."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    try:
        exam = InstitutionExam.objects.create(
            institution=institution,
            academic_session=session,
            academic_level=level,
            grade_scale=grade_scale,
            academic_period=academic_period,
            name=name,
            category=category,
            exam_type=exam_type,
            central_exam_type=central_exam_type,
            exam_date=exam_date,
            full_marks=full_marks,
            pass_mark=pass_mark,
        )
    except IntegrityError:
        return Response(
            {"detail": "An exam with this name already exists for this session and level."},
            status=status.HTTP_409_CONFLICT,
        )

    return Response(
        {
            "id": exam.id,
            "name": exam.name,
            "academic_period": exam.academic_period,
            "category": exam.category,
            "exam_type": (
                exam.central_exam_type.name
                if exam.central_exam_type_id
                else exam.exam_type
            ),
            "exam_type_id": exam.central_exam_type_id,
            "exam_date": exam.exam_date.isoformat() if exam.exam_date else None,
            "academic_session_id": exam.academic_session_id,
            "academic_level_id": exam.academic_level_id,
            "grade_scale_id": exam.grade_scale_id,
            "grade_scale": (
                exam.grade_scale.name if exam.grade_scale else None
            ),
            "full_marks": str(exam.full_marks),
            "pass_mark": str(exam.pass_mark),
            "is_published": exam.is_published,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_exam_students(request, exam_id):
    """List existing students for the exam's session and academic level."""
    try:
        institution = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        exam = InstitutionExam.objects.select_related(
            "academic_session", "academic_level"
        ).get(
            id=exam_id,
            institution=institution,
            academic_session__institution=institution,
            academic_level__institution=institution,
        )
    except InstitutionExam.DoesNotExist:
        return Response(
            {"detail": "Exam not found for this institution."},
            status=status.HTTP_404_NOT_FOUND,
        )

    enrollments = StudentEnrollment.objects.filter(
        institution=institution,
        academic_session=exam.academic_session,
        status=StudentEnrollment.STATUS_RUNNING,
    ).select_related("student")

    dynamic_ids = StudentEnrollmentAcademicValue.objects.filter(
        academic_level=exam.academic_level,
        value__iexact=exam.academic_level.name,
        enrollment__in=enrollments,
    ).values_list("enrollment_id", flat=True)

    enrollments = enrollments.filter(
        Q(id__in=dynamic_ids)
        | Q(class_name__iexact=exam.academic_level.name)
    ).order_by("roll", "student__name", "id")

    return Response({
        "count": enrollments.count(),
        "results": [
            {
                "enrollment_id": e.id,
                "student_id": e.student_id,
                "global_student_id": e.student.global_student_id,
                "student_name": e.student.name,
                "roll": e.roll,
                "class_name": e.class_name,
                "section": e.section,
            }
            for e in enrollments
        ],
    })


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_exam_subjects(request, exam_id):
    """List or add subjects to an institution-owned examination."""
    institution, assigned_department, is_owner = get_institution_department_access(request)
    if institution is None:
        return Response(
            {"detail": "Institution or department-admin access not found."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()
        if not settings_obj or not settings_obj.can_manage_marks:
            return Response(
                {"detail": "You do not have permission to manage marks."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        exam = InstitutionExam.objects.get(
            id=exam_id,
            institution=institution,
            academic_session__institution=institution,
            academic_level__institution=institution,
        )
    except InstitutionExam.DoesNotExist:
        return Response(
            {"detail": "Exam not found for this institution."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        items = exam.exam_subjects.filter(
            subject__is_active=True,
        ).select_related("subject")

        return Response({
            "count": items.count(),
            "results": [
                {
                    "id": item.id,
                    "subject_id": item.subject_id,
                    "subject": item.subject.name,
                    "code": item.subject.code,
                    "full_marks": str(item.full_marks),
                    "pass_mark": str(item.pass_mark),
                }
                for item in items
            ],
        })

    if request.method == "POST" and (exam.is_published or exam.has_been_published):
        return Response(
            {
                "detail": (
                    "Cannot modify exam subjects because this exam has already been published."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    data = request.data
    subject_id = data.get("subject_id")

    try:
        subject = Subject.objects.get(
            id=subject_id,
            is_active=True,
        )
    except (Subject.DoesNotExist, ValueError, TypeError):
        return Response(
            {"detail": "Valid active subject_id is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Only subjects assigned to this exam's academic level are allowed.
    if not InstitutionClassSubject.objects.filter(
        institution=institution,
        academic_level=exam.academic_level,
        subject=subject,
        is_active=True,
    ).exists():
        return Response(
            {
                "detail": (
                    "Assign this subject to the academic level "
                    "before adding it to the exam."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    from decimal import Decimal, InvalidOperation

    try:
        full_marks = Decimal(str(data.get("full_marks", "100")))
        pass_mark = Decimal(str(data.get("pass_mark", "33")))
    except (InvalidOperation, TypeError, ValueError):
        return Response(
            {"detail": "full_marks and pass_mark must be valid numbers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        not full_marks.is_finite()
        or not pass_mark.is_finite()
        or full_marks <= 0
        or pass_mark < 0
        or pass_mark > full_marks
    ):
        return Response(
            {"detail": "Require full_marks > 0 and 0 <= pass_mark <= full_marks."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    item, created = InstitutionExamSubject.objects.get_or_create(
        exam=exam,
        subject=subject,
        defaults={
            "full_marks": full_marks,
            "pass_mark": pass_mark,
        },
    )

    if not created:
        return Response(
            {"detail": "This subject is already assigned to the exam."},
            status=status.HTTP_409_CONFLICT,
        )

    return Response(
        {
            "id": item.id,
            "subject_id": item.subject_id,
            "subject": item.subject.name,
            "full_marks": str(item.full_marks),
            "pass_mark": str(item.pass_mark),
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_exam_marks(request, exam_subject_id):
    """List or save student marks for an exam subject."""
    institution, assigned_department, is_owner = get_institution_department_access(request)
    if institution is None:
        return Response(
            {"detail": "Institution or department-admin access not found."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()
        if not settings_obj or not settings_obj.can_manage_marks:
            return Response(
                {"detail": "You do not have permission to manage marks."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        exam_subject = InstitutionExamSubject.objects.select_related(
            "exam",
            "subject",
            "exam__academic_session",
            "exam__academic_level",
        ).get(
            id=exam_subject_id,
            exam__institution=institution,
            exam__academic_session__institution=institution,
            exam__academic_level__institution=institution,
        )
    except InstitutionExamSubject.DoesNotExist:
        return Response(
            {"detail": "Exam subject not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        exam = exam_subject.exam
        enrollments = StudentEnrollment.objects.filter(
            institution=institution,
            academic_session=exam.academic_session,
            status=StudentEnrollment.STATUS_RUNNING,
        ).select_related("student")

        if not is_owner:
            enrollments = enrollments.filter(department=assigned_department)

        # Support dynamic academic-level values and legacy class_name values.
        dynamic_enrollment_ids = StudentEnrollmentAcademicValue.objects.filter(
            academic_level=exam.academic_level,
            value__iexact=exam.academic_level.name,
            enrollment__in=enrollments,
        ).values_list("enrollment_id", flat=True)

        enrollments = enrollments.filter(
            Q(id__in=dynamic_enrollment_ids)
            | Q(
                class_name__iexact=exam.academic_level.name,
            )
        ).order_by("roll", "student__name", "id")

        saved_marks = {
            mark.enrollment_id: mark
            for mark in InstitutionExamMark.objects.filter(
                exam_subject=exam_subject,
                enrollment__in=enrollments,
            )
        }

        results = []
        for enrollment in enrollments:
            mark = saved_marks.get(enrollment.id)
            results.append({
                "id": mark.id if mark else None,
                "enrollment_id": enrollment.id,
                "student_name": enrollment.student.name,
                "roll": enrollment.roll,
                "class_name": enrollment.class_name,
                "section": enrollment.section,
                "marks_obtained": (
                    str(mark.marks_obtained)
                    if mark and mark.marks_obtained is not None
                    else None
                ),
                "is_absent": mark.is_absent if mark else False,
                "remarks": mark.remarks if mark else "",
            })

        return Response({
            "exam_subject_id": exam_subject.id,
            "subject": exam_subject.subject.name,
            "full_marks": str(exam_subject.full_marks),
            "pass_mark": str(exam_subject.pass_mark),
            "count": len(results),
            "results": results,
        })

    if request.method == "POST" and exam_subject.exam.is_published:
        return Response(
            {
                "detail": (
                    "Cannot modify marks after results are published. "
                    "Unpublish the exam first."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    data = request.data
    enrollment_id = data.get("enrollment_id")
    is_absent = data.get("is_absent", False)

    if not enrollment_id:
        return Response(
            {"detail": "enrollment_id is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not isinstance(is_absent, bool):
        return Response(
            {"detail": "is_absent must be true or false."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        enrollment = StudentEnrollment.objects.get(
            id=enrollment_id,
            institution=institution,
            academic_session=exam_subject.exam.academic_session,
            status=StudentEnrollment.STATUS_RUNNING,
        )
    except (
        StudentEnrollment.DoesNotExist,
        ValueError,
        TypeError,
    ):
        return Response(
            {"detail": "Student enrollment does not match this exam."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not is_owner and enrollment.department_id != assigned_department.id:
        return Response(
            {"detail": "You can only manage marks for your assigned department."},
            status=status.HTTP_403_FORBIDDEN,
        )

    exam_level = exam_subject.exam.academic_level
    level_value = StudentEnrollmentAcademicValue.objects.filter(
        enrollment=enrollment,
        academic_level=exam_level,
    ).values_list("value", flat=True).first()

    # Use the dynamic academic value when available. Legacy enrollments
    # without a value for this level fall back to class_name.
    enrolled_level_name = (
        level_value.strip()
        if level_value is not None and level_value.strip()
        else enrollment.class_name.strip()
    )

    if enrolled_level_name.casefold() != exam_level.name.strip().casefold():
        return Response(
            {"detail": "Student enrollment does not match this exam's academic level."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    from decimal import Decimal, InvalidOperation

    raw_marks = data.get("marks_obtained")

    if is_absent:
        marks_obtained = None
    else:
        if raw_marks is None or raw_marks == "":
            return Response(
                {
                    "detail": (
                        "marks_obtained is required unless the student "
                        "is marked absent."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            marks_obtained = Decimal(str(raw_marks))
        except (InvalidOperation, TypeError, ValueError):
            return Response(
                {"detail": "marks_obtained must be a valid number."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (
            not marks_obtained.is_finite()
            or marks_obtained < 0
            or marks_obtained > exam_subject.full_marks
        ):
            return Response(
                {
                    "detail": (
                        "marks_obtained must be between 0 and "
                        f"{exam_subject.full_marks}."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

    mark, created = InstitutionExamMark.objects.update_or_create(
        exam_subject=exam_subject,
        enrollment=enrollment,
        defaults={
            "marks_obtained": marks_obtained,
            "is_absent": is_absent,
            "remarks": str(data.get("remarks") or "").strip()[:255],
        },
    )

    return Response(
        {
            "id": mark.id,
            "exam_subject_id": exam_subject.id,
            "enrollment_id": enrollment.id,
            "marks_obtained": (
                str(mark.marks_obtained)
                if mark.marks_obtained is not None
                else None
            ),
            "is_absent": mark.is_absent,
            "remarks": mark.remarks,
            "created": created,
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["GET", "POST", "PATCH"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_grade_scales(request):
    """List or manage grading scales for the owner or assigned department."""
    institution, department, is_owner = get_institution_department_access(request)

    if institution is None:
        return Response(
            {"detail": "Institution access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    scope = {"institution": institution, "department": department}

    if is_owner and request.method == "GET" and request.query_params.get("department_id"):
        try:
            requested_department_id = int(request.query_params.get("department_id"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid department_id."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not InstitutionDepartmentProfile.objects.filter(
            institution=institution,
            department_id=requested_department_id,
            department__is_active=True,
        ).exists():
            return Response(
                {"detail": "Department not found for this institution."},
                status=status.HTTP_404_NOT_FOUND,
            )

        scope.pop("department", None)
        scope["department_id"] = requested_department_id

    if not is_owner:
        department_settings = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=department,
        ).first()

        if request.method != "GET" and not (
            department_settings and department_settings.can_manage_grade
        ):
            return Response(
                {"detail": "You do not have permission to manage grade scales."},
                status=status.HTTP_403_FORBIDDEN,
            )

    if request.method == "GET":
        scales = list(
            InstitutionGradeScale.objects.filter(
                **scope,
            ).prefetch_related("ranges")
        )

        def grade_scale_payload(scale, is_inherited=False):
            return {
                "id": scale.id,
                "name": scale.name,
                "maximum_gpa": str(scale.maximum_gpa),
                "is_default": scale.is_default,
                "is_active": scale.is_active,
                "is_inherited": is_inherited,
                "ranges": [
                    {
                        "id": item.id,
                        "grade_name": item.grade_name,
                        "min_percentage": str(item.min_percentage),
                        "max_percentage": str(item.max_percentage),
                        "grade_point": (
                            str(item.grade_point)
                            if item.grade_point is not None
                            else None
                        ),
                    }
                    for item in scale.ranges.all()
                ],
            }

        results = [grade_scale_payload(scale) for scale in scales]

        if not is_owner and not any(scale.is_active and scale.is_default for scale in scales):
            owner_scales = InstitutionGradeScale.objects.filter(
                institution=institution,
                department=None,
                is_active=True,
            ).prefetch_related("ranges")

            owner_default = owner_scales.filter(is_default=True).first()
            if owner_default is None:
                owner_default = owner_scales.order_by("id").first()

            if owner_default is not None:
                results.insert(0, grade_scale_payload(owner_default, True))

        return Response({
            "count": len(results),
            "results": results,
        })

    if request.method == "PATCH":
        from decimal import Decimal, InvalidOperation

        try:
            scale_id = int(request.data.get("id"))
            scale = InstitutionGradeScale.objects.get(
                id=scale_id,
                **scope,
            )
        except (TypeError, ValueError, InstitutionGradeScale.DoesNotExist):
            return Response(
                {"detail": "Grading scale not found for this institution or department."},
                status=status.HTTP_404_NOT_FOUND,
            )

        name = str(request.data.get("name", scale.name) or "").strip()
        if not name:
            return Response(
                {"detail": "name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            maximum_gpa = Decimal(str(request.data.get("maximum_gpa", scale.maximum_gpa)))
        except (InvalidOperation, TypeError, ValueError):
            return Response(
                {"detail": "maximum_gpa must be a valid number."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not maximum_gpa.is_finite() or maximum_gpa <= 0 or maximum_gpa > Decimal("999.99"):
            return Response(
                {"detail": "Maximum GPA must be greater than 0 and at most 999.99."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if InstitutionGradeScale.objects.filter(
            **scope,
            name__iexact=name,
        ).exclude(id=scale.id).exists():
            return Response(
                {"detail": "A grading scale with this name already exists."},
                status=status.HTTP_409_CONFLICT,
            )

        scale.name = name
        scale.maximum_gpa = maximum_gpa
        scale.save(update_fields=["name", "maximum_gpa"])

        return Response({
            "id": scale.id,
            "name": scale.name,
            "maximum_gpa": str(scale.maximum_gpa),
            "is_default": scale.is_default,
            "is_active": scale.is_active,
        })

    name = str(request.data.get("name") or "").strip()
    if not name:
        return Response(
            {"detail": "name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    from decimal import Decimal, InvalidOperation

    try:
        maximum_gpa = Decimal(str(request.data.get("maximum_gpa", "5.00")))
    except (InvalidOperation, TypeError, ValueError):
        return Response(
            {"detail": "maximum_gpa must be a valid number."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not maximum_gpa.is_finite() or maximum_gpa <= 0 or maximum_gpa > Decimal("999.99"):
        return Response(
            {"detail": "maximum_gpa must be greater than 0 and at most 999.99."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        with transaction.atomic():
            if InstitutionGradeScale.objects.filter(
                **scope,
                name__iexact=name,
            ).exists():
                return Response(
                    {"detail": "A grading scale with this name already exists."},
                    status=status.HTTP_409_CONFLICT,
                )

            make_default = request.data.get("is_default", False) is True

            if make_default:
                InstitutionGradeScale.objects.filter(
                    **scope,
                    is_default=True,
                ).update(is_default=False)

            scale = InstitutionGradeScale.objects.create(
                **scope,
                name=name,
                maximum_gpa=maximum_gpa,
                is_default=make_default,
                is_active=True,
            )
    except IntegrityError:
        return Response(
            {"detail": "A grading scale with this name already exists or could not be created."},
            status=status.HTTP_409_CONFLICT,
        )

    return Response(
        {
            "id": scale.id,
            "name": scale.name,
            "maximum_gpa": str(scale.maximum_gpa),
            "is_default": scale.is_default,
            "is_active": scale.is_active,
            "ranges": [],
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_grade_scales_reset(request):
    """Reset department grading to the owner default while preserving history."""
    institution, department, is_owner = get_institution_department_access(request)

    if institution is None or is_owner or department is None:
        return Response(
            {"detail": "Only a department administrator can reset to the owner default."},
            status=status.HTTP_403_FORBIDDEN,
        )

    settings = InstitutionDepartmentSettings.objects.filter(
        institution=institution,
        department=department,
    ).first()

    if not (settings and settings.can_manage_grade):
        return Response(
            {"detail": "You do not have permission to manage grade scales."},
            status=status.HTTP_403_FORBIDDEN,
        )

    owner_scales = InstitutionGradeScale.objects.filter(
        institution=institution,
        department=None,
        is_active=True,
    )
    owner_default = owner_scales.filter(is_default=True).first()
    if owner_default is None:
        owner_default = owner_scales.order_by("id").first()

    with transaction.atomic():
        InstitutionGradeScale.objects.filter(
            institution=institution,
            department=department,
        ).update(is_active=False, is_default=False)

        InstitutionExam.objects.filter(
            institution=institution,
            department=department,
            is_published=False,
            has_been_published=False,
        ).update(grade_scale=owner_default)

    return Response({
        "detail": "Department grading scale reset to owner default.",
        "inherited": True,
        "owner_grade_scale_id": owner_default.id if owner_default else None,
    })


@api_view(["PUT", "PATCH", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_grade_range_detail(request, scale_id, range_id):
    """Update or delete a grade range within the owner's or assigned department's scale."""
    from decimal import Decimal, InvalidOperation

    institution, department, is_owner = get_institution_department_access(request)

    if institution is None:
        return Response(
            {"detail": "Institution access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        department_settings = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=department,
        ).first()
        if not (department_settings and department_settings.can_manage_grade):
            return Response(
                {"detail": "You do not have permission to manage grade scales."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        scale = InstitutionGradeScale.objects.get(
            id=scale_id,
            institution=institution,
            department=department,
        )
        item = InstitutionGradeRange.objects.get(
            id=range_id,
            grade_scale=scale,
        )
    except (InstitutionGradeScale.DoesNotExist, InstitutionGradeRange.DoesNotExist, ValueError, TypeError):
        return Response(
            {"detail": "Grading scale or grade range not found for this institution or department."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    data = request.data
    grade_name = str(data.get("grade_name", item.grade_name) or "").strip()
    if not grade_name:
        return Response(
            {"detail": "grade_name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        minimum = Decimal(str(data.get("min_percentage", item.min_percentage)))
        maximum = Decimal(str(data.get("max_percentage", item.max_percentage)))
        raw_point = data.get("grade_point", item.grade_point)
        grade_point = Decimal(str(raw_point)) if raw_point not in (None, "") else None
    except (InvalidOperation, TypeError, ValueError):
        return Response(
            {"detail": "Percentage values and grade_point must be valid numbers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    values = [minimum, maximum]
    if grade_point is not None:
        values.append(grade_point)

    if (
        any(not value.is_finite() for value in values)
        or minimum < 0
        or maximum > 100
        or minimum > maximum
        or (
            grade_point is not None
            and (
                grade_point < 0
                or grade_point > scale.maximum_gpa
            )
        )
    ):
        return Response(
            {
                "detail": (
                    "Require 0 <= min_percentage <= max_percentage <= 100 "
                    "and 0 <= grade_point <= maximum_gpa."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    duplicates = scale.ranges.exclude(id=item.id)
    if duplicates.filter(grade_name__iexact=grade_name).exists():
        return Response(
            {"detail": "This grade name already exists in the scale."},
            status=status.HTTP_409_CONFLICT,
        )

    if duplicates.filter(
        min_percentage__lte=maximum,
        max_percentage__gte=minimum,
    ).exists():
        return Response(
            {"detail": "This percentage range overlaps an existing grade range."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    item.grade_name = grade_name
    item.min_percentage = minimum
    item.max_percentage = maximum
    item.grade_point = grade_point
    item.save(update_fields=[
        "grade_name",
        "min_percentage",
        "max_percentage",
        "grade_point",
    ])

    return Response({
        "id": item.id,
        "grade_name": item.grade_name,
        "min_percentage": str(item.min_percentage),
        "max_percentage": str(item.max_percentage),
        "grade_point": str(item.grade_point) if item.grade_point is not None else None,
    })


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_grade_ranges(request, scale_id):
    """List or add percentage ranges within the owner's or assigned department's scale."""
    institution, department, is_owner = get_institution_department_access(request)

    if institution is None:
        return Response(
            {"detail": "Institution access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        department_settings = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=department,
        ).first()
        if request.method == "POST" and not (
            department_settings and department_settings.can_manage_grade
        ):
            return Response(
                {"detail": "You do not have permission to manage grade scales."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        scale = InstitutionGradeScale.objects.get(
            id=scale_id,
            institution=institution,
            department=department,
        )
    except (InstitutionGradeScale.DoesNotExist, ValueError, TypeError):
        return Response(
            {"detail": "Grading scale not found for this institution or department."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        ranges = scale.ranges.all()
        return Response({
            "count": ranges.count(),
            "results": [
                {
                    "id": item.id,
                    "grade_name": item.grade_name,
                    "min_percentage": str(item.min_percentage),
                    "max_percentage": str(item.max_percentage),
                    "grade_point": (
                        str(item.grade_point)
                        if item.grade_point is not None
                        else None
                    ),
                }
                for item in ranges
            ],
        })

    from decimal import Decimal, InvalidOperation

    grade_name = str(request.data.get("grade_name") or "").strip()
    if not grade_name:
        return Response(
            {"detail": "grade_name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        minimum = Decimal(str(request.data.get("min_percentage")))
        maximum = Decimal(str(request.data.get("max_percentage")))
        raw_point = request.data.get("grade_point")
        grade_point = (
            Decimal(str(raw_point))
            if raw_point not in (None, "")
            else None
        )
    except (InvalidOperation, TypeError, ValueError):
        return Response(
            {"detail": "Percentage values and grade_point must be valid numbers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    values = [minimum, maximum]
    if grade_point is not None:
        values.append(grade_point)

    if (
        any(not value.is_finite() for value in values)
        or minimum < 0
        or maximum > 100
        or minimum > maximum
        or (
            grade_point is not None
            and (
                grade_point < 0
                or grade_point > scale.maximum_gpa
            )
        )
    ):
        return Response(
            {
                "detail": (
                    "Require 0 <= min_percentage <= max_percentage <= 100 "
                    "and 0 <= grade_point <= maximum_gpa."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    if scale.ranges.filter(grade_name__iexact=grade_name).exists():
        return Response(
            {"detail": "This grade name already exists in the scale."},
            status=status.HTTP_409_CONFLICT,
        )

    overlap = scale.ranges.filter(
        min_percentage__lte=maximum,
        max_percentage__gte=minimum,
    ).exists()
    if overlap:
        return Response(
            {"detail": "This percentage range overlaps an existing grade range."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    item = InstitutionGradeRange.objects.create(
        grade_scale=scale,
        grade_name=grade_name,
        min_percentage=minimum,
        max_percentage=maximum,
        grade_point=grade_point,
    )

    return Response(
        {
            "id": item.id,
            "grade_name": item.grade_name,
            "min_percentage": str(item.min_percentage),
            "max_percentage": str(item.max_percentage),
            "grade_point": (
                str(item.grade_point)
                if item.grade_point is not None
                else None
            ),
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_exam_publish(request, exam_id):
    """Publish or unpublish results with owner or department permission."""
    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )

    if institution is None:
        return Response(
            {"detail": "Institution profile not found or access denied."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()

        if not settings_obj or not settings_obj.can_publish_results:
            return Response(
                {"detail": "You do not have permission to publish or unpublish results."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        exam = InstitutionExam.objects.get(
            id=exam_id,
            institution=institution,
            academic_session__institution=institution,
            academic_level__institution=institution,
        )
    except InstitutionExam.DoesNotExist:
        return Response(
            {"detail": "Exam not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    publish = request.data.get("is_published")
    if not isinstance(publish, bool):
        return Response(
            {"detail": "is_published must be true or false."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    enrollments = StudentEnrollment.objects.filter(
        institution=institution,
        academic_session=exam.academic_session,
        status=StudentEnrollment.STATUS_RUNNING,
    )

    dynamic_enrollment_ids = StudentEnrollmentAcademicValue.objects.filter(
        academic_level=exam.academic_level,
        value__iexact=exam.academic_level.name,
        enrollment__in=enrollments,
    ).values_list("enrollment_id", flat=True)

    eligible_enrollments = enrollments.filter(
        Q(id__in=dynamic_enrollment_ids)
        | Q(class_name__iexact=exam.academic_level.name)
    )
    enrollment_ids = list(
        eligible_enrollments.values_list("id", flat=True)
    )

    if not is_owner:
        eligible_department_ids = set(
            eligible_enrollments.values_list(
                "department_id", flat=True
            ).distinct()
        )
        if (
            not eligible_department_ids
            or eligible_department_ids != {assigned_department.id}
        ):
            return Response(
                {
                    "detail": (
                        "Department Admin can publish or unpublish only "
                        "an exam whose eligible students all belong to "
                        "their assigned department."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

    if publish:
        if not exam.grade_scale_id:
            return Response(
                {
                    "detail": (
                        "Cannot publish: select a grade scale that covers "
                        "0.00 to 100.00 without gaps or overlaps."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        from decimal import Decimal

        grade_ranges = list(
            exam.grade_scale.ranges.all().order_by(
                "min_percentage", "id"
            )
        )

        valid_coverage = (
            bool(grade_ranges)
            and grade_ranges[0].min_percentage == Decimal("0.00")
            and grade_ranges[-1].max_percentage == Decimal("100.00")
        )

        if valid_coverage:
            for index in range(1, len(grade_ranges)):
                previous = grade_ranges[index - 1]
                current = grade_ranges[index]

                if (
                    current.min_percentage
                    != previous.max_percentage + Decimal("0.01")
                ):
                    valid_coverage = False
                    break

        if not valid_coverage:
            return Response(
                {
                    "detail": (
                        "Cannot publish: the selected grade scale must "
                        "cover 0.00 to 100.00 without gaps or overlaps."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        exam_subjects = list(
            InstitutionExamSubject.objects.filter(exam=exam)
        )
        if not exam_subjects:
            return Response(
                {"detail": "Add at least one subject before publishing."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not enrollment_ids:
            return Response(
                {"detail": "No eligible students found for this exam."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        marks = InstitutionExamMark.objects.filter(
            exam_subject__in=exam_subjects,
            enrollment_id__in=enrollment_ids,
        )
        saved_marks = {
            (mark.exam_subject_id, mark.enrollment_id): mark
            for mark in marks
        }

        missing = []
        for enrollment_id in enrollment_ids:
            for exam_subject in exam_subjects:
                mark = saved_marks.get((exam_subject.id, enrollment_id))
                if mark is None or (
                    not mark.is_absent and mark.marks_obtained is None
                ):
                    missing.append({
                        "enrollment_id": enrollment_id,
                        "exam_subject_id": exam_subject.id,
                    })

        if missing:
            return Response(
                {
                    "detail": "Cannot publish: some student marks are incomplete.",
                    "incomplete_entries": len(missing),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

    exam.is_published = publish
    update_fields = ["is_published", "updated_at"]

    if publish and not exam.has_been_published:
        exam.has_been_published = True
        update_fields.append("has_been_published")

    # Freeze the grading configuration on the first successful publish.
    # Keep the original snapshot when the exam is unpublished and republished.
    if publish and exam.grading_snapshot is None:
        scale = exam.grade_scale
        snapshot_ranges = scale.ranges.all().order_by("min_percentage", "id")
        exam.grading_snapshot = {
            "grade_scale_id": scale.id,
            "name": scale.name,
            "maximum_gpa": str(scale.maximum_gpa),
            "is_active": scale.is_active,
            "ranges": [
                {
                    "id": grade_range.id,
                    "grade_name": grade_range.grade_name,
                    "min_percentage": str(grade_range.min_percentage),
                    "max_percentage": str(grade_range.max_percentage),
                    "grade_point": (
                        str(grade_range.grade_point)
                        if grade_range.grade_point is not None
                        else None
                    ),
                }
                for grade_range in snapshot_ranges
            ],
        }
        update_fields.append("grading_snapshot")

    exam.save(update_fields=update_fields)

    return Response({
        "exam_id": exam.id,
        "is_published": exam.is_published,
        "detail": "Results published." if publish else "Results unpublished.",
    })


@api_view(["GET"])
@permission_classes([AllowAny])
def institution_public_exam_list(request, username):
    """List only published exams for a public institution profile."""
    try:
        profile = InstitutionProfile.objects.get(
            identity__username=username,
            identity__is_active=True,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    exams = InstitutionExam.objects.filter(
        institution=profile,
        academic_session__institution=profile,
        academic_level__institution=profile,
        is_published=True,
    ).select_related(
        "academic_session",
        "academic_level",
        "grade_scale",
        "central_exam_type",
    ).order_by(
        "-exam_date",
        "-id",
    )

    session_id = request.query_params.get("academic_session_id")
    level_id = request.query_params.get("academic_level_id")
    academic_period = str(
        request.query_params.get("academic_period") or ""
    ).strip()

    if session_id:
        exams = exams.filter(academic_session_id=session_id)
    if level_id:
        exams = exams.filter(academic_level_id=level_id)
    if academic_period:
        exams = exams.filter(academic_period=academic_period)

    return Response({
        "count": exams.count(),
        "results": [
            {
                "id": exam.id,
                "name": exam.name,
                "academic_period": exam.academic_period,
                "category": exam.category,
                "exam_type": (
                    exam.central_exam_type.name
                    if exam.central_exam_type_id
                    else exam.exam_type
                ),
                "exam_date": (
                    exam.exam_date.isoformat()
                    if exam.exam_date else None
                ),
                "academic_session_id": exam.academic_session_id,
                "academic_session": exam.academic_session.name,
                "academic_level_id": exam.academic_level_id,
                "academic_level": exam.academic_level.name,
                "grade_scale": (
                    exam.grade_scale.name if exam.grade_scale else None
                ),
                "is_published": True,
            }
            for exam in exams
        ],
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def institution_exam_results(request, exam_id):
    """Calculate subject-wise and overall results for an institution exam."""
    from decimal import Decimal

    institution, assigned_department, is_owner = (
        get_institution_department_access(request)
    )
    if institution is None:
        return Response(
            {"detail": "Institution or department-admin access not found."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=assigned_department,
        ).first()
        if not settings_obj or not settings_obj.can_manage_results:
            return Response(
                {"detail": "You do not have permission to manage results."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        exam = InstitutionExam.objects.select_related(
            "academic_session",
            "academic_level",
            "grade_scale",
        ).get(
            id=exam_id,
            institution=institution,
            academic_session__institution=institution,
            academic_level__institution=institution,
        )
    except InstitutionExam.DoesNotExist:
        return Response(
            {"detail": "Exam not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    exam_subjects = list(
        InstitutionExamSubject.objects.filter(
            exam=exam,
        ).select_related("subject").order_by("subject__name", "id")
    )

    if not exam_subjects:
        return Response(
            {
                "exam_id": exam.id,
                "exam_name": exam.name,
                "status": "INCOMPLETE",
                "detail": "Add at least one subject before calculating results.",
                "count": 0,
                "results": [],
                "statistics": {
                    "total_students": 0,
                    "completed": 0,
                    "incomplete": 0,
                    "passed": 0,
                    "failed": 0,
                    "pass_rate": None,
                },
            }
        )

    enrollments = StudentEnrollment.objects.filter(
        institution=institution,
        academic_session=exam.academic_session,
        status=StudentEnrollment.STATUS_RUNNING,
    ).select_related("student").prefetch_related("student__profile_photos")

    if not is_owner:
        enrollments = enrollments.filter(
            department=assigned_department,
        )

    department_id = request.query_params.get("department_id")
    if department_id:
        try:
            department_id = int(department_id)
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid department_id."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not is_owner and department_id != assigned_department.id:
            return Response(
                {"detail": "You can only access results for your assigned department."},
                status=status.HTTP_403_FORBIDDEN,
            )
        enrollments = enrollments.filter(department_id=department_id)

    search_query = str(request.query_params.get("search", "")).strip()
    if search_query:
        enrollments = enrollments.filter(
            Q(student__name__icontains=search_query)
            | Q(roll__icontains=search_query)
            | Q(student__global_student_id__icontains=search_query)
        )

    dynamic_enrollment_ids = StudentEnrollmentAcademicValue.objects.filter(
        academic_level=exam.academic_level,
        value__iexact=exam.academic_level.name,
        enrollment__in=enrollments,
    ).values_list("enrollment_id", flat=True)

    enrollments = list(
        enrollments.filter(
            Q(id__in=dynamic_enrollment_ids)
            | Q(class_name__iexact=exam.academic_level.name)
        ).order_by("roll", "student__name", "id")
    )

    enrollment_ids = [item.id for item in enrollments]
    subject_ids = [item.id for item in exam_subjects]

    saved_marks = {
        (mark.exam_subject_id, mark.enrollment_id): mark
        for mark in InstitutionExamMark.objects.filter(
            exam_subject_id__in=subject_ids,
            enrollment_id__in=enrollment_ids,
        )
    }

    grading_snapshot = exam.grading_snapshot
    grade_ranges = []

    if grading_snapshot and isinstance(grading_snapshot, dict):
        grade_ranges = [
            {
                "min_percentage": Decimal(item["min_percentage"]),
                "max_percentage": Decimal(item["max_percentage"]),
                "grade_name": item["grade_name"],
                "grade_point": (
                    Decimal(item["grade_point"])
                    if item.get("grade_point") is not None
                    else None
                ),
            }
            for item in grading_snapshot.get("ranges", [])
        ]
    elif exam.grade_scale and exam.grade_scale.is_active:
        grade_ranges = [
            {
                "min_percentage": grade_range.min_percentage,
                "max_percentage": grade_range.max_percentage,
                "grade_name": grade_range.grade_name,
                "grade_point": grade_range.grade_point,
            }
            for grade_range in exam.grade_scale.ranges.all().order_by(
                "min_percentage"
            )
        ]

    def grade_for_percentage(percentage):
        for grade_range in grade_ranges:
            if (
                grade_range["min_percentage"]
                <= percentage
                <= grade_range["max_percentage"]
            ):
                return {
                    "grade": grade_range["grade_name"],
                    "grade_point": (
                        str(grade_range["grade_point"])
                        if grade_range["grade_point"] is not None
                        else None
                    ),
                }
        return {"grade": None, "grade_point": None}

    results = []
    completed_count = 0
    incomplete_count = 0
    passed_count = 0
    failed_count = 0

    for enrollment in enrollments:
        subject_results = []
        total_obtained = Decimal("0")
        total_full_marks = Decimal("0")
        all_subjects_entered = True
        all_subjects_passed = True
        subject_grade_points = []
        all_grade_points_available = bool(grade_ranges)

        for exam_subject in exam_subjects:
            mark = saved_marks.get((exam_subject.id, enrollment.id))
            full_marks = exam_subject.full_marks
            pass_mark = exam_subject.pass_mark
            total_full_marks += full_marks

            if mark is None:
                all_subjects_entered = False
                subject_results.append({
                    "exam_subject_id": exam_subject.id,
                    "subject_id": exam_subject.subject_id,
                    "subject": exam_subject.subject.name,
                    "marks_obtained": None,
                    "full_marks": str(full_marks),
                    "pass_mark": str(pass_mark),
                    "percentage": None,
                    "grade": None,
                    "grade_point": None,
                    "is_absent": False,
                    "status": "INCOMPLETE",
                })
                continue

            if mark.is_absent:
                all_subjects_passed = False
                subject_results.append({
                    "exam_subject_id": exam_subject.id,
                    "subject_id": exam_subject.subject_id,
                    "subject": exam_subject.subject.name,
                    "marks_obtained": None,
                    "full_marks": str(full_marks),
                    "pass_mark": str(pass_mark),
                    "percentage": None,
                    "grade": None,
                    "grade_point": None,
                    "is_absent": True,
                    "status": "ABSENT",
                })
                continue

            obtained = mark.marks_obtained
            if obtained is None:
                all_subjects_entered = False
                subject_results.append({
                    "exam_subject_id": exam_subject.id,
                    "subject_id": exam_subject.subject_id,
                    "subject": exam_subject.subject.name,
                    "marks_obtained": None,
                    "full_marks": str(full_marks),
                    "pass_mark": str(pass_mark),
                    "percentage": None,
                    "grade": None,
                    "grade_point": None,
                    "is_absent": False,
                    "status": "INCOMPLETE",
                })
                continue

            total_obtained += obtained
            percentage = (
                obtained * Decimal("100") / full_marks
                if full_marks > 0
                else Decimal("0")
            )
            grade_data = grade_for_percentage(percentage)
            subject_passed = obtained >= pass_mark

            if not subject_passed:
                all_subjects_passed = False

            if grade_data["grade_point"] is None:
                all_grade_points_available = False
            else:
                subject_grade_points.append(
                    Decimal(grade_data["grade_point"])
                )

            subject_results.append({
                "exam_subject_id": exam_subject.id,
                "subject_id": exam_subject.subject_id,
                "subject": exam_subject.subject.name,
                "marks_obtained": str(obtained),
                "full_marks": str(full_marks),
                "pass_mark": str(pass_mark),
                "percentage": str(percentage.quantize(Decimal("0.01"))),
                "grade": grade_data["grade"],
                "grade_point": grade_data["grade_point"],
                "is_absent": False,
                "status": "PASS" if subject_passed else "FAIL",
            })

        percentage = (
            total_obtained * Decimal("100") / total_full_marks
            if total_full_marks > 0
            else Decimal("0")
        )

        if not all_subjects_entered:
            overall_status = "INCOMPLETE"
            overall_grade = None
            gpa = None
            incomplete_count += 1
        else:
            completed_count += 1
            overall_status = "PASS" if all_subjects_passed else "FAIL"

            if all_subjects_passed:
                passed_count += 1
            else:
                failed_count += 1

            overall_grade_data = grade_for_percentage(percentage)
            overall_grade = overall_grade_data["grade"]

            if (
                all_subjects_passed
                and all_grade_points_available
                and len(subject_grade_points) == len(exam_subjects)
            ):
                gpa = str(
                    (
                        sum(subject_grade_points) / Decimal(len(subject_grade_points))
                    ).quantize(Decimal("0.01"))
                )
            else:
                gpa = None

        results.append({
            "enrollment_id": enrollment.id,
            "student_name": enrollment.student.name,
            "global_student_id": enrollment.student.global_student_id,
            "profile_photo": next(
                (
                    photo.photo.url
                    for photo in enrollment.student.profile_photos.all()
                    if photo.is_current and photo.photo
                ),
                None,
            ),
            "roll": enrollment.roll,
            "class_name": enrollment.class_name,
            "section": enrollment.section,
            "total_obtained": str(total_obtained),
            "total_full_marks": str(total_full_marks),
            "percentage": (
                str(percentage.quantize(Decimal("0.01")))
                if all_subjects_entered
                else None
            ),
            "grade": overall_grade,
            "gpa": gpa,
            "status": overall_status,
            "subjects": subject_results,
        })

    # Automatic merit roll: complete results first, then fewer failed
    # subjects, higher total marks, and higher individual marks.
    def merit_sort_key(result):
        subjects = result["subjects"]
        failed_subjects = sum(
            1 for subject in subjects
            if subject.get("status") in ("FAIL", "ABSENT")
        )
        subject_marks = sorted(
            (
                Decimal(str(subject["marks_obtained"]))
                if subject.get("marks_obtained") is not None
                else Decimal("-1")
                for subject in subjects
            ),
            reverse=True,
        )
        return (
            result["status"] == "INCOMPLETE",
            failed_subjects,
            -Decimal(result["total_obtained"]),
            tuple(-mark for mark in subject_marks),
            result["enrollment_id"],
        )

    results.sort(key=merit_sort_key)
    for merit_roll, result in enumerate(results, start=1):
        result["merit_roll"] = merit_roll

    pass_rate = (
        str(
            (
                Decimal(passed_count) * Decimal("100")
                / Decimal(completed_count)
            ).quantize(Decimal("0.01"))
        )
        if completed_count
        else None
    )

    return Response({
        "exam_id": exam.id,
        "exam_name": exam.name,
        "category": exam.category,
        "academic_session_id": exam.academic_session_id,
        "academic_level_id": exam.academic_level_id,
        "grade_scale_id": (
            grading_snapshot.get("grade_scale_id")
            if grading_snapshot
            else exam.grade_scale_id
        ),
        "grade_scale": (
            grading_snapshot.get("name")
            if grading_snapshot
            else (exam.grade_scale.name if exam.grade_scale else None)
        ),
        "status": "CALCULATED",
        "count": len(results),
        "results": results,
        "statistics": {
            "total_students": len(results),
            "completed": completed_count,
            "incomplete": incomplete_count,
            "passed": passed_count,
            "failed": failed_count,
            "pass_rate": pass_rate,
        },
    })


@api_view(["GET"])
@permission_classes([AllowAny])
def institution_public_exam_results(request, username, exam_id):
    """Calculate subject-wise and overall results for an institution exam."""
    from decimal import Decimal

    try:
        institution = InstitutionProfile.objects.get(
            identity__username=username,
            identity__is_active=True,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        exam = InstitutionExam.objects.select_related(
            "academic_session",
            "academic_level",
            "grade_scale",
        ).get(
            id=exam_id,
            institution=institution,
            academic_session__institution=institution,
            academic_level__institution=institution,
            is_published=True,
        )
    except InstitutionExam.DoesNotExist:
        return Response(
            {"detail": "Exam not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    exam_subjects = list(
        InstitutionExamSubject.objects.filter(
            exam=exam,
        ).select_related("subject").order_by("subject__name", "id")
    )

    if not exam_subjects:
        return Response(
            {
                "exam_id": exam.id,
                "exam_name": exam.name,
                "status": "INCOMPLETE",
                "detail": "Add at least one subject before calculating results.",
                "count": 0,
                "results": [],
                "statistics": {
                    "total_students": 0,
                    "completed": 0,
                    "incomplete": 0,
                    "passed": 0,
                    "failed": 0,
                    "pass_rate": None,
                },
            }
        )

    enrollments = StudentEnrollment.objects.filter(
        institution=institution,
        academic_session=exam.academic_session,
        status=StudentEnrollment.STATUS_RUNNING,
    ).select_related("student").prefetch_related("student__profile_photos")

    department_id = request.query_params.get("department_id")
    if department_id:
        try:
            department_id = int(department_id)
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid department_id."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        enrollments = enrollments.filter(department_id=department_id)

    search_query = str(request.query_params.get("search", "")).strip()
    if search_query:
        enrollments = enrollments.filter(
            Q(student__name__icontains=search_query)
            | Q(roll__icontains=search_query)
            | Q(student__global_student_id__icontains=search_query)
        )

    dynamic_enrollment_ids = StudentEnrollmentAcademicValue.objects.filter(
        academic_level=exam.academic_level,
        value__iexact=exam.academic_level.name,
        enrollment__in=enrollments,
    ).values_list("enrollment_id", flat=True)

    enrollments = list(
        enrollments.filter(
            Q(id__in=dynamic_enrollment_ids)
            | Q(class_name__iexact=exam.academic_level.name)
        ).order_by("roll", "student__name", "id")
    )

    enrollment_ids = [item.id for item in enrollments]
    subject_ids = [item.id for item in exam_subjects]

    saved_marks = {
        (mark.exam_subject_id, mark.enrollment_id): mark
        for mark in InstitutionExamMark.objects.filter(
            exam_subject_id__in=subject_ids,
            enrollment_id__in=enrollment_ids,
        )
    }

    grading_snapshot = exam.grading_snapshot
    grade_ranges = []

    if grading_snapshot and isinstance(grading_snapshot, dict):
        grade_ranges = [
            {
                "min_percentage": Decimal(item["min_percentage"]),
                "max_percentage": Decimal(item["max_percentage"]),
                "grade_name": item["grade_name"],
                "grade_point": (
                    Decimal(item["grade_point"])
                    if item.get("grade_point") is not None
                    else None
                ),
            }
            for item in grading_snapshot.get("ranges", [])
        ]
    elif exam.grade_scale and exam.grade_scale.is_active:
        grade_ranges = [
            {
                "min_percentage": grade_range.min_percentage,
                "max_percentage": grade_range.max_percentage,
                "grade_name": grade_range.grade_name,
                "grade_point": grade_range.grade_point,
            }
            for grade_range in exam.grade_scale.ranges.all().order_by(
                "min_percentage"
            )
        ]

    def grade_for_percentage(percentage):
        for grade_range in grade_ranges:
            if (
                grade_range["min_percentage"]
                <= percentage
                <= grade_range["max_percentage"]
            ):
                return {
                    "grade": grade_range["grade_name"],
                    "grade_point": (
                        str(grade_range["grade_point"])
                        if grade_range["grade_point"] is not None
                        else None
                    ),
                }
        return {"grade": None, "grade_point": None}

    results = []
    completed_count = 0
    incomplete_count = 0
    passed_count = 0
    failed_count = 0

    for enrollment in enrollments:
        subject_results = []
        total_obtained = Decimal("0")
        total_full_marks = Decimal("0")
        all_subjects_entered = True
        all_subjects_passed = True
        subject_grade_points = []
        all_grade_points_available = bool(grade_ranges)

        for exam_subject in exam_subjects:
            mark = saved_marks.get((exam_subject.id, enrollment.id))
            full_marks = exam_subject.full_marks
            pass_mark = exam_subject.pass_mark
            total_full_marks += full_marks

            if mark is None:
                all_subjects_entered = False
                subject_results.append({
                    "exam_subject_id": exam_subject.id,
                    "subject_id": exam_subject.subject_id,
                    "subject": exam_subject.subject.name,
                    "marks_obtained": None,
                    "full_marks": str(full_marks),
                    "pass_mark": str(pass_mark),
                    "percentage": None,
                    "grade": None,
                    "grade_point": None,
                    "is_absent": False,
                    "status": "INCOMPLETE",
                })
                continue

            if mark.is_absent:
                all_subjects_passed = False
                subject_results.append({
                    "exam_subject_id": exam_subject.id,
                    "subject_id": exam_subject.subject_id,
                    "subject": exam_subject.subject.name,
                    "marks_obtained": None,
                    "full_marks": str(full_marks),
                    "pass_mark": str(pass_mark),
                    "percentage": None,
                    "grade": None,
                    "grade_point": None,
                    "is_absent": True,
                    "status": "ABSENT",
                })
                continue

            obtained = mark.marks_obtained
            if obtained is None:
                all_subjects_entered = False
                subject_results.append({
                    "exam_subject_id": exam_subject.id,
                    "subject_id": exam_subject.subject_id,
                    "subject": exam_subject.subject.name,
                    "marks_obtained": None,
                    "full_marks": str(full_marks),
                    "pass_mark": str(pass_mark),
                    "percentage": None,
                    "grade": None,
                    "grade_point": None,
                    "is_absent": False,
                    "status": "INCOMPLETE",
                })
                continue

            total_obtained += obtained
            percentage = (
                obtained * Decimal("100") / full_marks
                if full_marks > 0
                else Decimal("0")
            )
            grade_data = grade_for_percentage(percentage)
            subject_passed = obtained >= pass_mark

            if not subject_passed:
                all_subjects_passed = False

            if grade_data["grade_point"] is None:
                all_grade_points_available = False
            else:
                subject_grade_points.append(
                    Decimal(grade_data["grade_point"])
                )

            subject_results.append({
                "exam_subject_id": exam_subject.id,
                "subject_id": exam_subject.subject_id,
                "subject": exam_subject.subject.name,
                "marks_obtained": str(obtained),
                "full_marks": str(full_marks),
                "pass_mark": str(pass_mark),
                "percentage": str(percentage.quantize(Decimal("0.01"))),
                "grade": grade_data["grade"],
                "grade_point": grade_data["grade_point"],
                "is_absent": False,
                "status": "PASS" if subject_passed else "FAIL",
            })

        percentage = (
            total_obtained * Decimal("100") / total_full_marks
            if total_full_marks > 0
            else Decimal("0")
        )

        if not all_subjects_entered:
            overall_status = "INCOMPLETE"
            overall_grade = None
            gpa = None
            incomplete_count += 1
        else:
            completed_count += 1
            overall_status = "PASS" if all_subjects_passed else "FAIL"

            if all_subjects_passed:
                passed_count += 1
            else:
                failed_count += 1

            overall_grade_data = grade_for_percentage(percentage)
            overall_grade = overall_grade_data["grade"]

            if (
                all_subjects_passed
                and all_grade_points_available
                and len(subject_grade_points) == len(exam_subjects)
            ):
                gpa = str(
                    (
                        sum(subject_grade_points) / Decimal(len(subject_grade_points))
                    ).quantize(Decimal("0.01"))
                )
            else:
                gpa = None

        results.append({
            "enrollment_id": enrollment.id,
            "student_name": enrollment.student.name,
            "profile_photo": next(
                (
                    photo.photo.url
                    for photo in enrollment.student.profile_photos.all()
                    if photo.is_current and photo.photo
                ),
                None,
            ),
            "roll": enrollment.roll,
            "class_name": enrollment.class_name,
            "section": enrollment.section,
            "total_obtained": str(total_obtained),
            "total_full_marks": str(total_full_marks),
            "percentage": (
                str(percentage.quantize(Decimal("0.01")))
                if all_subjects_entered
                else None
            ),
            "grade": overall_grade,
            "gpa": gpa,
            "status": overall_status,
            "subjects": subject_results,
        })

    # Automatic merit roll: complete results first, then fewer failed
    # subjects, higher total marks, and higher individual marks.
    def merit_sort_key(result):
        subjects = result["subjects"]
        failed_subjects = sum(
            1 for subject in subjects
            if subject.get("status") in ("FAIL", "ABSENT")
        )
        subject_marks = sorted(
            (
                Decimal(str(subject["marks_obtained"]))
                if subject.get("marks_obtained") is not None
                else Decimal("-1")
                for subject in subjects
            ),
            reverse=True,
        )
        return (
            result["status"] == "INCOMPLETE",
            failed_subjects,
            -Decimal(result["total_obtained"]),
            tuple(-mark for mark in subject_marks),
            result["enrollment_id"],
        )

    results.sort(key=merit_sort_key)
    for merit_roll, result in enumerate(results, start=1):
        result["merit_roll"] = merit_roll

    pass_rate = (
        str(
            (
                Decimal(passed_count) * Decimal("100")
                / Decimal(completed_count)
            ).quantize(Decimal("0.01"))
        )
        if completed_count
        else None
    )

    return Response({
        "exam_id": exam.id,
        "exam_name": exam.name,
        "category": exam.category,
        "academic_session_id": exam.academic_session_id,
        "academic_level_id": exam.academic_level_id,
        "grade_scale_id": (
            grading_snapshot.get("grade_scale_id")
            if grading_snapshot
            else exam.grade_scale_id
        ),
        "grade_scale": (
            grading_snapshot.get("name")
            if grading_snapshot
            else (exam.grade_scale.name if exam.grade_scale else None)
        ),
        "status": "CALCULATED",
        "count": len(results),
        "results": results,
        "statistics": {
            "total_students": len(results),
            "completed": completed_count,
            "incomplete": incomplete_count,
            "passed": passed_count,
            "failed": failed_count,
            "pass_rate": pass_rate,
        },
    })




@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_exam_results_send_email(request, exam_id):
    """Email published exam results to students and their guardians."""
    from django.conf import settings

    try:
        institution = InstitutionProfile.objects.get(
            identity=request.user,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        exam = InstitutionExam.objects.get(
            id=exam_id,
            institution=institution,
            academic_session__institution=institution,
            academic_level__institution=institution,
        )
    except InstitutionExam.DoesNotExist:
        return Response(
            {"detail": "Exam not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if not exam.is_published:
        return Response(
            {"detail": "Publish the exam results before sending emails."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not settings.EMAIL_HOST or not settings.EMAIL_HOST_USER or not settings.EMAIL_HOST_PASSWORD:
        return Response(
            {"detail": "SMTP is not configured. No emails were sent."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    department_id = request.data.get("department_id")
    params = {}

    if department_id not in (None, ""):
        try:
            department_id = int(department_id)
            if department_id <= 0:
                raise ValueError
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid department_id."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        params["department_id"] = department_id

    # Reuse the existing result calculation, including its grading and merit logic.
    from rest_framework.test import APIRequestFactory, force_authenticate

    internal_request = APIRequestFactory().get(
        "/internal-results/",
        data=params,
    )
    force_authenticate(internal_request, user=request.user)
    calculated = institution_exam_results(internal_request, exam_id)

    if calculated.status_code != status.HTTP_200_OK:
        return Response(
            {"detail": "Could not calculate exam results."},
            status=calculated.status_code,
        )

    data = calculated.data
    if data.get("status") != "CALCULATED":
        return Response(
            {"detail": "Exam results are not ready to send."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    rows = data.get("results", [])
    enrollment_ids = [
        row["enrollment_id"]
        for row in rows
        if row.get("enrollment_id") is not None
    ]
    enrollments = StudentEnrollment.objects.filter(
        institution=institution,
        academic_session=exam.academic_session,
        id__in=enrollment_ids,
    ).select_related("student")
    enrollment_map = {item.id: item for item in enrollments}

    sent = 0
    skipped = 0
    failed = 0

    for row in rows:
        enrollment = enrollment_map.get(row.get("enrollment_id"))
        if enrollment is None:
            skipped += 1
            continue

        student = enrollment.student
        recipients = list(dict.fromkeys(
            address.strip().lower()
            for address in (student.email, student.guardian_email)
            if address and address.strip()
        ))

        if not recipients:
            skipped += 1
            continue

        subject_lines = [
            (
                f"- {item.get('subject', 'Subject')}: "
                f"{item.get('marks_obtained') if item.get('marks_obtained') is not None else 'Not entered'}"
                f"/{item.get('full_marks', '-')}; "
                f"Grade: {item.get('grade') or '-'}; "
                f"Status: {item.get('status', '-')}"
            )
            for item in row.get("subjects", [])
        ]

        message = "\n".join([
            f"Exam: {exam.name}",
            f"Institution: {institution.institution_name}",
            f"Student: {row.get('student_name', student.name)}",
            f"Class: {row.get('class_name', enrollment.class_name)}",
            f"Section: {row.get('section') or enrollment.section or '-'}",
            f"Roll: {row.get('roll') or enrollment.roll or '-'}",
            f"Merit Roll: {row.get('merit_roll') or '-'}",
            f"Total: {row.get('total_obtained', '-')}/{row.get('total_full_marks', '-')}",
            f"Percentage: {row.get('percentage') or '-'}%",
            f"Grade: {row.get('grade') or '-'}",
            f"GPA: {row.get('gpa') or '-'}",
            f"Overall Status: {row.get('status', '-')}",
            "",
            "Subject-wise results:",
            *subject_lines,
        ])

        for recipient in recipients:
            try:
                count = send_mail(
                    subject=f"Exam Result: {exam.name}",
                    message=message,
                    from_email=settings.DEFAULT_FROM_EMAIL or settings.EMAIL_HOST_USER,
                    recipient_list=[recipient],
                    fail_silently=False,
                )
                if count:
                    sent += 1
                else:
                    failed += 1
            except Exception:
                failed += 1

    return Response({
        "exam_id": exam.id,
        "sent": sent,
        "skipped": skipped,
        "failed": failed,
        "detail": "Email sending process completed.",
    })


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_grade_scale_versions(request, scale_id):
    """List immutable grading versions or save a new version when config changes."""
    from decimal import Decimal, InvalidOperation

    institution, department, is_owner = get_institution_department_access(request)

    if institution is None:
        return Response(
            {"detail": "Institution access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    scope = {"institution": institution, "department": department}

    if is_owner and request.method == "GET" and request.query_params.get("department_id"):
        try:
            requested_department_id = int(request.query_params.get("department_id"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid department_id."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not InstitutionDepartmentProfile.objects.filter(
            institution=institution,
            department_id=requested_department_id,
            department__is_active=True,
        ).exists():
            return Response(
                {"detail": "Department not found for this institution."},
                status=status.HTTP_404_NOT_FOUND,
            )

        scope.pop("department", None)
        scope["department_id"] = requested_department_id

    if is_owner and request.method != "GET" and request.query_params.get("department_id"):
        return Response(
            {"detail": "Owner access to department grade versions is read-only."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not is_owner:
        department_settings = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=department,
        ).first()

        if request.method != "GET" and not (
            department_settings and department_settings.can_manage_grade
        ):
            return Response(
                {"detail": "You do not have permission to manage grade scales."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        scale = InstitutionGradeScale.objects.get(
            id=scale_id,
            **scope,
        )
    except InstitutionGradeScale.DoesNotExist:
        return Response(
            {"detail": "Grading scale not found for this institution or department."},
            status=status.HTTP_404_NOT_FOUND,
        )

    def version_payload(version):
        return {
            "id": version.id,
            "version_number": version.version_number,
            "name": version.name,
            "maximum_gpa": str(version.maximum_gpa),
            "ranges": version.ranges_snapshot,
            "is_active": version.is_active,
            "created_at": version.created_at.isoformat(),
        }

    if request.method == "GET":
        versions = scale.versions.all()
        return Response({
            "active_version_id": scale.active_version_id,
            "count": versions.count(),
            "results": [version_payload(v) for v in versions],
        })

    data = request.data
    name = str(data.get("name", scale.name) or "").strip()
    if not name:
        return Response(
            {"detail": "name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        maximum_gpa = Decimal(str(data.get("maximum_gpa", scale.maximum_gpa)))
        raw_ranges = data.get("ranges")
        if not isinstance(raw_ranges, list) or not raw_ranges:
            raise ValueError("ranges must be a non-empty list")

        normalized_ranges = []
        seen_names = set()

        for item in raw_ranges:
            if not isinstance(item, dict):
                raise ValueError("Each range must be an object.")

            grade_name = str(item.get("grade_name") or "").strip()
            minimum = Decimal(str(item.get("min_percentage")))
            maximum = Decimal(str(item.get("max_percentage")))
            raw_point = item.get("grade_point")
            point = Decimal(str(raw_point)) if raw_point not in (None, "") else None

            if not grade_name:
                raise ValueError("Every range requires a grade_name.")
            if grade_name.casefold() in seen_names:
                raise ValueError("Grade names must be unique.")
            seen_names.add(grade_name.casefold())

            values = [minimum, maximum]
            if point is not None:
                values.append(point)

            if (
                any(not value.is_finite() for value in values)
                or minimum < 0
                or maximum > 100
                or minimum > maximum
                or (point is not None and (point < 0 or point > maximum_gpa))
            ):
                raise ValueError("Invalid percentage range or grade point.")

            normalized_ranges.append({
                "grade_name": grade_name,
                "min_percentage": f"{minimum:.2f}",
                "max_percentage": f"{maximum:.2f}",
                "grade_point": f"{point:.2f}" if point is not None else None,
            })

    except (InvalidOperation, TypeError, ValueError, KeyError) as exc:
        return Response(
            {"detail": str(exc) or "Invalid grading configuration."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        not maximum_gpa.is_finite()
        or maximum_gpa <= 0
        or maximum_gpa > Decimal("999.99")
    ):
        return Response(
            {"detail": "maximum_gpa must be greater than 0 and at most 999.99."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    normalized_ranges.sort(
        key=lambda item: (
            -Decimal(item["min_percentage"]),
            item["grade_name"].casefold(),
        )
    )

    for previous, current in zip(normalized_ranges, normalized_ranges[1:]):
        if Decimal(current["max_percentage"]) >= Decimal(previous["min_percentage"]):
            return Response(
                {"detail": "This percentage range overlaps another grade range."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    if Decimal(normalized_ranges[-1]["min_percentage"]) != Decimal("0.00"):
        return Response(
            {"detail": "Grade ranges must start at 0.00 percent."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if Decimal(normalized_ranges[0]["max_percentage"]) != Decimal("100.00"):
        return Response(
            {"detail": "Grade ranges must end at 100.00 percent."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    with transaction.atomic():
        scale = InstitutionGradeScale.objects.select_for_update().get(
            id=scale.id,
            **scope,
        )
        latest = scale.versions.order_by("-version_number").first()

        current_config = {
            "name": scale.name,
            "maximum_gpa": f"{Decimal(scale.maximum_gpa):.2f}",
            "ranges": sorted(
                [
                    {
                        "grade_name": r.grade_name,
                        "min_percentage": f"{Decimal(r.min_percentage):.2f}",
                        "max_percentage": f"{Decimal(r.max_percentage):.2f}",
                        "grade_point": (
                            f"{Decimal(r.grade_point):.2f}"
                            if r.grade_point is not None else None
                        ),
                    }
                    for r in scale.ranges.all()
                ],
                key=lambda item: (
                    -Decimal(item["min_percentage"]),
                    item["grade_name"].casefold(),
                ),
            ),
        }
        requested_config = {
            "name": name,
            "maximum_gpa": f"{maximum_gpa:.2f}",
            "ranges": normalized_ranges,
        }

        if current_config == requested_config and latest is not None:
            version = latest
            created = False
            scale.is_active = True
            if not is_owner:
                InstitutionGradeScale.objects.filter(
                    **scope, is_default=True
                ).exclude(id=scale.id).update(is_default=False)
                scale.is_default = True
            scale.save(update_fields=["is_active", "is_default", "updated_at"])
        else:
            version = InstitutionGradeScaleVersion.objects.create(
                grade_scale=scale,
                version_number=(latest.version_number + 1) if latest else 1,
                name=name,
                maximum_gpa=maximum_gpa,
                ranges_snapshot=normalized_ranges,
                is_active=True,
            )
            scale.versions.exclude(id=version.id).update(is_active=False)

            scale.name = name
            scale.maximum_gpa = maximum_gpa
            scale.active_version = version
            scale.is_active = True
            update_fields = [
                "name", "maximum_gpa", "active_version", "is_active", "updated_at"
            ]
            if not is_owner:
                InstitutionGradeScale.objects.filter(
                    **scope, is_default=True
                ).exclude(id=scale.id).update(is_default=False)
                scale.is_default = True
                update_fields.append("is_default")
            scale.save(update_fields=update_fields)

            scale.ranges.all().delete()
            InstitutionGradeRange.objects.bulk_create([
                InstitutionGradeRange(
                    grade_scale=scale,
                    grade_name=item["grade_name"],
                    min_percentage=Decimal(item["min_percentage"]),
                    max_percentage=Decimal(item["max_percentage"]),
                    grade_point=(
                        Decimal(item["grade_point"])
                        if item["grade_point"] is not None else None
                    ),
                )
                for item in normalized_ranges
            ])
            created = True

    return Response(
        {
            "created": created,
            "active_version_id": scale.active_version_id,
            "version": version_payload(version),
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_grade_scale_activate_version(request, scale_id, version_id):
    """Activate a saved grading version and restore its ranges atomically."""
    from decimal import Decimal

    institution, department, is_owner = get_institution_department_access(request)

    if institution is None:
        return Response(
            {"detail": "Institution access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    scope = {"institution": institution, "department": department}

    if not is_owner:
        department_settings = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=department,
        ).first()

        if not (
            department_settings and department_settings.can_manage_grade
        ):
            return Response(
                {"detail": "You do not have permission to manage grade scales."},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        scale = InstitutionGradeScale.objects.get(
            id=scale_id,
            **scope,
        )
        version = InstitutionGradeScaleVersion.objects.get(
            id=version_id,
            grade_scale=scale,
        )
    except (
        InstitutionGradeScale.DoesNotExist,
        InstitutionGradeScaleVersion.DoesNotExist,
    ):
        return Response(
            {"detail": "Grading scale or version not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    with transaction.atomic():
        scale = InstitutionGradeScale.objects.select_for_update().get(
            id=scale.id,
            **scope,
        )
        version = InstitutionGradeScaleVersion.objects.get(
            id=version.id,
            grade_scale=scale,
        )

        scale.versions.exclude(id=version.id).update(is_active=False)
        version.is_active = True
        version.save(update_fields=["is_active"])

        scale.name = version.name
        scale.maximum_gpa = version.maximum_gpa
        scale.active_version = version
        scale.is_active = True
        update_fields = ["name", "maximum_gpa", "active_version", "is_active", "updated_at"]
        if not is_owner:
            InstitutionGradeScale.objects.filter(
                **scope, is_default=True
            ).exclude(id=scale.id).update(is_default=False)
            scale.is_default = True
            update_fields.append("is_default")
        scale.save(update_fields=update_fields)

        scale.ranges.all().delete()
        InstitutionGradeRange.objects.bulk_create([
            InstitutionGradeRange(
                grade_scale=scale,
                grade_name=item["grade_name"],
                min_percentage=Decimal(item["min_percentage"]),
                max_percentage=Decimal(item["max_percentage"]),
                grade_point=(
                    Decimal(item["grade_point"])
                    if item.get("grade_point") is not None else None
                ),
            )
            for item in version.ranges_snapshot
        ])

    return Response({
        "detail": "Grading version activated.",
        "active_version_id": version.id,
        "version_number": version.version_number,
        "name": version.name,
        "maximum_gpa": str(version.maximum_gpa),
        "ranges": version.ranges_snapshot,
    })


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def institution_attendance_monthly_public(request, username):
    """
    Return monthly student attendance sheet for the authenticated institution.

    H (Holiday) is derived from weekly holidays and specific institution holidays.
    StudentAttendance stores only P/A/L.
    """

    from calendar import monthrange
    from datetime import date, timedelta

    try:
        institution = InstitutionProfile.objects.get(
            identity__username=username,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        year = int(request.query_params.get("year"))
        month = int(request.query_params.get("month"))
    except (TypeError, ValueError):
        today = date.today()
        year = today.year
        month = today.month

    if month < 1 or month > 12:
        return Response(
            {"detail": "Invalid month."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if year < 2000 or year > 2100:
        return Response(
            {"detail": "Invalid year."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    session_id = request.query_params.get("academic_session")
    academic_filters_raw = request.query_params.get("academic_filters")
    academic_filters = {}

    if academic_filters_raw:
        try:
            parsed_filters = json.loads(academic_filters_raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            return Response(
                {"detail": "Invalid academic filters."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(parsed_filters, dict):
            return Response(
                {"detail": "Academic filters must be an object."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        academic_filters = parsed_filters

    enrollments = (
        StudentEnrollment.objects
        .filter(
            institution=institution,
        )
        .select_related(
            "student",
            "academic_session",
            "department",
        )
        .prefetch_related(
            "academic_values__academic_level",
        )
    )

    if session_id:
        try:
            enrollments = enrollments.filter(
                academic_session_id=int(session_id)
            )
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid academic session."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    department_id = request.query_params.get("department_id")
    if department_id:
        try:
            department_id = int(department_id)
            if department_id <= 0:
                raise ValueError
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid department."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        enrollments = enrollments.filter(
            department_id=department_id,
            institution__departments__id=department_id,
            institution__departments__is_active=True,
        )

    available_academic_periods = list(
        enrollments.exclude(academic_period="")
        .values_list("academic_period", flat=True)
        .distinct()
        .order_by("academic_period")
    )

    academic_period = str(
        request.query_params.get("academic_period") or ""
    ).strip()

    if academic_period:
        enrollments = enrollments.filter(
            academic_period=academic_period
        )

    global_student_id = str(
        request.query_params.get("global_student_id", "")
    ).strip()

    if global_student_id:
        enrollments = enrollments.filter(
            student__global_student_id=global_student_id
        )

    if academic_filters:
        for level_id, selected_value in academic_filters.items():
            try:
                level_id = int(level_id)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid academic level."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            selected_value = str(selected_value or "").strip()
            if not selected_value or selected_value == "all":
                continue

            level_exists = InstitutionAcademicLevel.objects.filter(
                id=level_id,
                institution=institution,
            ).exists()

            if not level_exists:
                return Response(
                    {"detail": "Academic level not found."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            enrollments = enrollments.filter(
                academic_values__academic_level_id=level_id,
                academic_values__value=selected_value,
            )

    enrollments = enrollments.order_by(
        "roll",
        "student__name",
        "id",
    )

    first_day = date(year, month, 1)
    last_day_number = monthrange(year, month)[1]
    last_day = date(year, month, last_day_number)

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    weekly_holidays = set(
        settings_obj.weekly_holidays
        if settings_obj and isinstance(
            settings_obj.weekly_holidays,
            list,
        )
        else []
    )

    holiday_ranges = InstitutionHoliday.objects.filter(
        institution=institution,
        academic_session_id=int(session_id) if session_id else None,
        from_date__lte=last_day,
        to_date__gte=first_day,
        is_active=True,
    )

    holidays = {}

    for holiday in holiday_ranges:
        current_date = max(holiday.from_date, first_day)
        holiday_end = min(holiday.to_date, last_day)

        while current_date <= holiday_end:
            holidays[current_date] = holiday.name
            current_date += timedelta(days=1)

    attendance_records = StudentAttendance.objects.filter(
        enrollment__in=enrollments,
        date__range=(first_day, last_day),
    ).values(
        "enrollment_id",
        "date",
        "status",
    )

    attendance_map = {
        (
            record["enrollment_id"],
            record["date"],
        ): record["status"]
        for record in attendance_records
    }

    today = date.today()

    dates = []

    for day in range(1, last_day_number + 1):
        current_date = date(year, month, day)

        if current_date in holidays:
            status_code = "H"
            holiday_name = holidays[current_date]
        elif current_date.weekday() in weekly_holidays:
            status_code = "H"
            holiday_name = "Weekly Holiday"
        else:
            status_code = None
            holiday_name = None

        dates.append(
            {
                "date": current_date.isoformat(),
                "day": day,
                "weekday": current_date.strftime("%A"),
                "is_today": current_date == today,
                "is_past": current_date < today,
                "is_future": current_date > today,
                "is_holiday": status_code == "H",
                "holiday_name": holiday_name,
                "default_status": (
                    "H"
                    if status_code == "H"
                    else ("" if current_date > today else "P")
                ),
            }
        )

    students = []

    for enrollment in enrollments:
        daily = {}

        for date_info in dates:
            current_date = date.fromisoformat(
                date_info["date"]
            )

            if date_info["is_holiday"]:
                daily[str(date_info["day"])] = "H"
                continue

            if date_info["is_future"]:
                daily[str(date_info["day"])] = ""
                continue

            saved_status = attendance_map.get(
                (enrollment.id, current_date)
            )

            daily[str(date_info["day"])] = (
                saved_status
                if saved_status
                else "P"
            )

        students.append(
            {
                "enrollment_id": enrollment.id,
                "student_id": enrollment.student_id,
                "global_student_id": (
                    enrollment.student.global_student_id
                ),
                "student_name": enrollment.student.name,
                "photo": (
                    request.build_absolute_uri(current_photo.photo.url)
                    if (
                        current_photo := next(
                            (
                                photo
                                for photo in enrollment.student.profile_photos.all()
                                if photo.is_current and photo.photo
                            ),
                            None,
                        )
                    )
                    else None
                ),
                "roll": enrollment.roll,
                "class_name": enrollment.class_name,
                "academic_period": enrollment.academic_period,
                "department": (
                    {
                        "id": enrollment.department_id,
                        "name": enrollment.department.name,
                    }
                    if enrollment.department
                    else None
                ),
                "section": enrollment.section,
                "academic_values": [
                    {
                        "id": value.id,
                        "academic_level_id": value.academic_level_id,
                        "type": value.academic_level.level_type,
                        "name": value.academic_level.name,
                        "parent": value.academic_level.parent,
                        "value": value.value,
                    }
                    for value in enrollment.academic_values.all()
                ],
                "academic_session": {
                    "id": enrollment.academic_session_id,
                    "name": enrollment.academic_session.name,
                    "is_current": (
                        enrollment.academic_session.is_current
                    ),
                },
                "attendance": daily,
            }
        )

    return Response(
        {
            "year": year,
            "month": month,
            "days_in_month": last_day_number,
            "today": today.isoformat(),
            "dates": dates,
            "students": students,
            "available_academic_periods": available_academic_periods,
            "count": len(students),
        }
    )


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def institution_staff_attendance_monthly_public(request, username):
    """
    Return monthly attendance for active running teachers and staff.

    This is completely separate from student attendance.

    Staff can come from two independent sources:
    - Deepafy staff: InstitutionStaffService
    - Manual staff: UnclaimedPerson

    No academic session, class, section, or student enrollment data is used.
    """

    from calendar import monthrange
    from datetime import date, timedelta

    try:
        institution = InstitutionProfile.objects.get(
            identity__username=username,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )


    try:
        year = int(request.query_params.get("year"))
        month = int(request.query_params.get("month"))
    except (TypeError, ValueError):
        today = date.today()
        year = today.year
        month = today.month

    if month < 1 or month > 12:
        return Response(
            {"detail": "Invalid month."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if year < 2000 or year > 2100:
        return Response(
            {"detail": "Invalid year."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    staff_services = list(
        InstitutionStaffService.objects
        .filter(
            institution=institution,
            status=InstitutionStaffService.STATUS_RUNNING,
            is_active=True,
        )
        .select_related("identity")
        .order_by(
            "designation",
            "identity__first_name",
            "identity__last_name",
            "identity_id",
        )
    )

    manual_staff = list(
        UnclaimedPerson.objects
        .filter(
            institution=institution,
            status=UnclaimedPerson.STATUS_RUNNING,
            is_active=True,
        )
        .order_by(
            "designation",
            "full_name",
            "id",
        )
    )

    first_day = date(year, month, 1)
    last_day_number = monthrange(year, month)[1]
    last_day = date(year, month, last_day_number)

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    weekly_holidays = set(
        settings_obj.weekly_holidays
        if settings_obj
        and isinstance(settings_obj.weekly_holidays, list)
        else []
    )

    holiday_ranges = InstitutionHoliday.objects.filter(
        institution=institution,
        from_date__lte=last_day,
        to_date__gte=first_day,
        is_active=True,
    )

    holidays = {}

    for holiday in holiday_ranges:
        current_date = max(holiday.from_date, first_day)
        holiday_end = min(holiday.to_date, last_day)

        while current_date <= holiday_end:
            holidays[current_date] = holiday.name
            current_date += timedelta(days=1)

    attendance_records = (
        InstitutionStaffAttendance.objects
        .filter(date__range=(first_day, last_day))
        .filter(
            Q(staff_service__in=staff_services)
            | Q(unclaimed_person__in=manual_staff)
        )
        .values(
            "staff_service_id",
            "unclaimed_person_id",
            "date",
            "status",
            "check_in_time",
        )
    )

    attendance_map = {}
    attendance_time_map = {}

    for record in attendance_records:
        if record["staff_service_id"] is not None:
            attendance_map[
                (
                    "deepafy",
                    record["staff_service_id"],
                    record["date"],
                )
            ] = record["status"]
            if record["check_in_time"]:
                attendance_time_map[
                    ("deepafy", record["staff_service_id"], record["date"])
                ] = timezone.localtime(
                    record["check_in_time"]
                ).strftime("%I:%M %p")

        if record["unclaimed_person_id"] is not None:
            attendance_map[
                (
                    "manual",
                    record["unclaimed_person_id"],
                    record["date"],
                )
            ] = record["status"]
            if record["check_in_time"]:
                attendance_time_map[
                    ("manual", record["unclaimed_person_id"], record["date"])
                ] = timezone.localtime(
                    record["check_in_time"]
                ).strftime("%I:%M %p")

    today = date.today()
    dates = []

    for day in range(1, last_day_number + 1):
        current_date = date(year, month, day)

        if current_date in holidays:
            status_code = "H"
            holiday_name = holidays[current_date]
        elif current_date.weekday() in weekly_holidays:
            status_code = "H"
            holiday_name = "Weekly Holiday"
        else:
            status_code = None
            holiday_name = None

        dates.append(
            {
                "date": current_date.isoformat(),
                "day": day,
                "weekday": current_date.strftime("%A"),
                "is_today": current_date == today,
                "is_past": current_date < today,
                "is_future": current_date > today,
                "is_holiday": status_code == "H",
                "holiday_name": holiday_name,
                "default_status": status_code,
            }
        )

    teachers_staff = []

    for service in staff_services:
        daily = {}
        daily_times = {}

        for date_info in dates:
            current_date = date.fromisoformat(
                date_info["date"]
            )

            if date_info["is_holiday"]:
                daily[str(date_info["day"])] = "H"
                continue

            saved_status = attendance_map.get(
                ("deepafy", service.id, current_date)
            )

            daily[str(date_info["day"])] = saved_status
            daily_times[str(date_info["day"])] = attendance_time_map.get(
                ("deepafy", service.id, current_date)
            )

        teachers_staff.append(
            {
                "staff_source": "deepafy",
                "staff_service_id": service.id,
                "unclaimed_person_id": None,
                "identity_id": service.identity_id,
                "name": (
                    f"{service.identity.first_name or ''} "
                    f"{service.identity.last_name or ''}"
                ).strip() or service.identity.username,
                "username": service.identity.username,
                "designation": service.designation,
                "department": service.department,
                "attendance": daily,
                "check_in_times": daily_times,
            }
        )

    for person in manual_staff:
        daily = {}
        daily_times = {}

        for date_info in dates:
            current_date = date.fromisoformat(
                date_info["date"]
            )

            if date_info["is_holiday"]:
                daily[str(date_info["day"])] = "H"
                continue

            saved_status = attendance_map.get(
                ("manual", person.id, current_date)
            )

            daily[str(date_info["day"])] = saved_status
            daily_times[str(date_info["day"])] = attendance_time_map.get(
                ("manual", person.id, current_date)
            )

        teachers_staff.append(
            {
                "staff_source": "manual",
                "staff_service_id": None,
                "unclaimed_person_id": person.id,
                "identity_id": None,
                "name": person.full_name,
                "username": None,
                "designation": person.designation,
                "department": person.department,
                "attendance": daily,
                "check_in_times": daily_times,
            }
        )

    teachers_staff.sort(
        key=lambda staff: (
            (staff["designation"] or "").lower(),
            (staff["name"] or "").lower(),
        )
    )

    return Response(
        {
            "year": year,
            "month": month,
            "days_in_month": last_day_number,
            "today": today.isoformat(),
            "dates": dates,
            "teachers_staff": teachers_staff,
            "count": len(teachers_staff),
        }
    )


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def institution_academic_sessions_public(request, username):
    """
    List or create academic sessions for the authenticated institution.
    """

    try:
        profile = InstitutionProfile.objects.get(
            identity__username=username,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        sessions = InstitutionAcademicSession.objects.filter(
            institution=profile,
            is_active=True,
        )

        return Response({
            "count": sessions.count(),
            "results": [
                {
                    "id": session.id,
                    "name": session.name,
                    "start_date": session.start_date.isoformat(),
                    "end_date": session.end_date.isoformat(),
                    "status": session.status,
                    "is_current": session.is_current,
                    "is_active": session.is_active,
                }
                for session in sessions
            ],
        })

    data = request.data

    name = str(data.get("name") or "").strip()
    start_date = data.get("start_date")
    end_date = data.get("end_date")
    session_status = str(
        data.get("status")
        or InstitutionAcademicSession.STATUS_UPCOMING
    ).strip().upper()

    if not name:
        return Response(
            {"detail": "Session name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not start_date or not end_date:
        return Response(
            {"detail": "Start date and end date are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    valid_statuses = {
        choice[0]
        for choice in InstitutionAcademicSession.STATUS_CHOICES
    }

    if session_status not in valid_statuses:
        return Response(
            {"detail": "Invalid session status."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if InstitutionAcademicSession.objects.filter(
        institution=profile,
        name=name,
    ).exists():
        return Response(
            {"detail": "This session already exists for this institution."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        from datetime import date, timedelta, timedelta

        parsed_start = date.fromisoformat(str(start_date))
        parsed_end = date.fromisoformat(str(end_date))
    except ValueError:
        return Response(
            {"detail": "Invalid date format. Use YYYY-MM-DD."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if parsed_end < parsed_start:
        return Response(
            {"detail": "End date cannot be before start date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    is_current = bool(data.get("is_current", False))

    if is_current:
        InstitutionAcademicSession.objects.filter(
            institution=profile,
            is_current=True,
        ).update(is_current=False)

    session = InstitutionAcademicSession.objects.create(
        institution=profile,
        name=name,
        start_date=parsed_start,
        end_date=parsed_end,
        status=session_status,
        is_current=is_current,
    )

    return Response(
        {
            "id": session.id,
            "name": session.name,
            "start_date": session.start_date.isoformat(),
            "end_date": session.end_date.isoformat(),
            "status": session.status,
            "is_current": session.is_current,
            "is_active": session.is_active,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def institution_selected_departments_public(request, username):
    """List or save the authenticated institution's selected global departments."""
    try:
        profile = InstitutionProfile.objects.get(
            identity__username=username,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "PUT":
        department_ids = request.data.get("department_ids")
        if not isinstance(department_ids, list):
            return Response(
                {"detail": "department_ids must be a list."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            department_ids = list({int(value) for value in department_ids})
        except (TypeError, ValueError):
            return Response(
                {"detail": "Every department ID must be an integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        departments = Department.objects.filter(
            id__in=department_ids,
            is_active=True,
        )
        if departments.count() != len(department_ids):
            return Response(
                {"detail": "One or more departments do not exist or are inactive."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        profile.departments.set(departments)

    selected = profile.departments.filter(is_active=True).order_by("name")
    return Response({
        "results": [
            {
                "id": department.id,
                "name": department.name,
                "code": department.code,
            }
            for department in selected
        ],
    })


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def institution_attendance_weekly_holidays_public(request, username):
    """
    Get or update weekly holidays for the institution.
    Weekday values follow Python convention:
    Monday=0 ... Sunday=6.
    """

    try:
        institution = InstitutionProfile.objects.get(
            identity__username=username,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    if request.method == "GET":
        weekly_holidays = settings_obj.weekly_holidays if settings_obj else []

        if not isinstance(weekly_holidays, list):
            weekly_holidays = []

        return Response({
            "weekly_holidays": weekly_holidays,
            "attendance_details_visibility": (
                settings_obj.attendance_details_visibility
                if settings_obj
                else InstitutionAttendanceSettings.ATTENDANCE_DETAILS_PUBLIC
            ),
        })

    weekly_holidays = request.data.get("weekly_holidays")

    if not isinstance(weekly_holidays, list):
        return Response(
            {"detail": "weekly_holidays must be a list."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        weekly_holidays = sorted(
            set(int(day) for day in weekly_holidays)
        )
    except (TypeError, ValueError):
        return Response(
            {"detail": "Weekly holiday values must be integers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if any(day < 0 or day > 6 for day in weekly_holidays):
        return Response(
            {"detail": "Weekly holiday values must be between 0 and 6."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    settings_obj.weekly_holidays = weekly_holidays
    settings_obj.save(update_fields=["weekly_holidays", "updated_at"])

    return Response({
        "weekly_holidays": weekly_holidays,
    })



@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([AllowAny])
def institution_attendance_details_public(request, username):
    """
    Return person-level attendance records subject to institution visibility.
    """
    from datetime import date as date_type

    institution = InstitutionProfile.objects.filter(
        identity__username=username,
        is_active=True,
    ).first()

    if institution is None:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    settings_obj = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    visibility = (
        settings_obj.attendance_details_visibility
        if settings_obj
        else InstitutionAttendanceSettings.ATTENDANCE_DETAILS_PUBLIC
    )

    user = request.user
    authenticated = bool(user and user.is_authenticated)

    is_owner = authenticated and InstitutionProfile.objects.filter(
        identity=user,
        id=institution.id,
        is_active=True,
    ).exists()

    is_admin = False
    if authenticated and not is_owner:
        is_admin = InstitutionDepartmentAdmin.objects.filter(
            institution=institution,
            identity=user,
            is_active=True,
            department__is_active=True,
        ).exists()

    if visibility == InstitutionAttendanceSettings.ATTENDANCE_DETAILS_OWNER_ONLY:
        if not is_owner:
            return Response(
                {"detail": "Attendance details are restricted to the institution owner."},
                status=status.HTTP_403_FORBIDDEN,
            )

    elif visibility == InstitutionAttendanceSettings.ATTENDANCE_DETAILS_ADMIN_ONLY:
        if not (is_owner or is_admin):
            return Response(
                {"detail": "Attendance details are restricted to the institution owner and department admins."},
                status=status.HTTP_403_FORBIDDEN,
            )

    category = request.query_params.get("category", "").strip().lower()
    attendance_status = request.query_params.get("status", "").strip().upper()

    if category not in {"students", "teachers", "staff"}:
        return Response(
            {"detail": "category must be students, teachers, or staff."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if attendance_status not in {"", "ALL", "P", "L", "A"}:
        return Response(
            {"detail": "status must be ALL, P, L, or A."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    raw_date = request.query_params.get("date")
    try:
        attendance_date = (
            date_type.fromisoformat(raw_date)
            if raw_date
            else timezone.localdate()
        )
    except (TypeError, ValueError):
        return Response(
            {"detail": "date must use YYYY-MM-DD format."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        page = max(1, int(request.query_params.get("page", "1")))
        page_size = min(
            100,
            max(1, int(request.query_params.get("page_size", "20"))),
        )
    except (TypeError, ValueError):
        return Response(
            {"detail": "page and page_size must be integers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    search = request.query_params.get("search", "").strip()
    class_name = request.query_params.get("class_name", "").strip()
    section = request.query_params.get("section", "").strip()

    if category == "students":
        if not settings_obj or not settings_obj.student_attendance_enabled:
            return Response({
                "available": False,
                "detail": (
                    "Individual student attendance details are unavailable "
                    "because Student Attendance Integration is OFF."
                ),
                "category": category,
                "date": attendance_date.isoformat(),
                "count": 0,
                "results": [],
                "page": page,
                "page_size": page_size,
            })

        records = StudentAttendance.objects.filter(
            enrollment__institution=institution,
            date=attendance_date,
        )
        if attendance_status in {"P", "L", "A"}:
            records = records.filter(status=attendance_status)

        records = records.select_related(
            "enrollment",
            "enrollment__student",
        ).order_by(
            "enrollment__class_name",
            "enrollment__section",
            "enrollment__roll",
            "enrollment__student__name",
        )

        if class_name:
            records = records.filter(enrollment__class_name=class_name)

        if section:
            records = records.filter(enrollment__section=section)

        if search:
            records = records.filter(
                Q(enrollment__student__name__icontains=search)
                | Q(enrollment__student__global_student_id__icontains=search)
                | Q(enrollment__roll__icontains=search)
            )

        count = records.count()
        start = (page - 1) * page_size

        results = [
            {
                "id": record.id,
                "person_id": record.enrollment.student_id,
                "name": record.enrollment.student.name,
                "global_student_id": record.enrollment.student.global_student_id,
                "class_name": record.enrollment.class_name,
                "section": record.enrollment.section,
                "roll": record.enrollment.roll,
                "status": record.status,
            }
            for record in records[start:start + page_size]
        ]

    else:
        if not settings_obj or not settings_obj.staff_attendance_enabled:
            return Response({
                "available": False,
                "detail": (
                    "Individual teacher/staff attendance details are unavailable "
                    "because Staff Attendance Integration is OFF."
                ),
                "category": category,
                "date": attendance_date.isoformat(),
                "count": 0,
                "results": [],
                "page": page,
                "page_size": page_size,
            })

        person_type = "TEACHER" if category == "teachers" else "STAFF"

        records = InstitutionStaffAttendance.objects.filter(
            date=attendance_date,
        )
        if attendance_status in {"P", "L", "A"}:
            records = records.filter(status=attendance_status)

        records = records.filter(
            Q(staff_service__institution=institution)
            | Q(unclaimed_person__institution=institution)
        ).filter(
            Q(staff_service__person_type=person_type)
            | Q(unclaimed_person__person_type=person_type)
        ).select_related(
            "staff_service__identity",
            "unclaimed_person",
        ).order_by("id")

        if search:
            records = records.filter(
                Q(staff_service__identity__first_name__icontains=search)
                | Q(staff_service__identity__last_name__icontains=search)
                | Q(staff_service__identity__username__icontains=search)
                | Q(staff_service__designation__icontains=search)
                | Q(staff_service__department__icontains=search)
                | Q(unclaimed_person__full_name__icontains=search)
                | Q(unclaimed_person__designation__icontains=search)
                | Q(unclaimed_person__department__icontains=search)
            )

        count = records.count()
        start = (page - 1) * page_size
        results = []

        for record in records[start:start + page_size]:
            if record.staff_service_id:
                service = record.staff_service
                identity = service.identity
                name = " ".join(
                    part for part in [
                        identity.first_name,
                        identity.last_name,
                    ] if part
                ) or identity.username

                designation = service.designation
                department = service.department
            elif record.unclaimed_person_id:
                person = record.unclaimed_person
                name = person.full_name
                designation = person.designation
                department = person.department
            else:
                continue

            results.append({
                "id": record.id,
                "person_id": (
                    f"service-{record.staff_service_id}"
                    if record.staff_service_id
                    else f"unclaimed-{record.unclaimed_person_id}"
                ),
                "name": name,
                "username": (
                    identity.username if record.staff_service_id else None
                ),
                "designation": designation,
                "department": department,
                "status": record.status,
            })

    return Response({
        "available": True,
        "category": category,
        "date": attendance_date.isoformat(),
        "status": attendance_status,
        "count": count,
        "page": page,
        "page_size": page_size,
        "total_pages": (count + page_size - 1) // page_size,
        "results": results,
    })


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def institution_attendance_holidays_public(request, username):
    """
    List or create institution holiday date ranges for an academic session.
    """

    from datetime import date, timedelta

    try:
        institution = InstitutionProfile.objects.get(
            identity__username=username,
            is_active=True,
        )
    except InstitutionProfile.DoesNotExist:
        return Response(
            {"detail": "Institution profile not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        session_id = request.query_params.get("academic_session")

        holidays = InstitutionHoliday.objects.filter(
            institution=institution,
            is_active=True,
        )

        if session_id:
            try:
                holidays = holidays.filter(
                    academic_session_id=int(session_id)
                )
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid academic session."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        holidays = holidays.select_related(
            "academic_session",
        ).order_by("from_date", "id")

        return Response({
            "count": holidays.count(),
            "results": [
                {
                    "id": holiday.id,
                    "academic_session": (
                        holiday.academic_session_id
                    ),
                    "academic_session_name": (
                        holiday.academic_session.name
                        if holiday.academic_session
                        else None
                    ),
                    "from_date": holiday.from_date.isoformat(),
                    "to_date": holiday.to_date.isoformat(),
                    "total_days": holiday.total_days,
                    "name": holiday.name,
                    "is_active": holiday.is_active,
                }
                for holiday in holidays
            ],
        })

    data = request.data

    session_id = data.get("academic_session")
    from_date_raw = data.get("from_date")
    to_date_raw = data.get("to_date")
    name = str(data.get("name") or "").strip()

    if not session_id:
        return Response(
            {"detail": "Academic session is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        session = InstitutionAcademicSession.objects.get(
            id=int(session_id),
            institution=institution,
            is_active=True,
        )
    except (
        TypeError,
        ValueError,
        InstitutionAcademicSession.DoesNotExist,
    ):
        return Response(
            {"detail": "Academic session not found."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not from_date_raw:
        return Response(
            {"detail": "From date is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        from_date = date.fromisoformat(str(from_date_raw))
        to_date = (
            date.fromisoformat(str(to_date_raw))
            if to_date_raw
            else from_date
        )
    except ValueError:
        return Response(
            {"detail": "Invalid holiday date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if from_date > to_date:
        return Response(
            {"detail": "From date cannot be after to date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not name:
        return Response(
            {"detail": "Holiday name is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        from_date < session.start_date
        or to_date > session.end_date
    ):
        return Response(
            {
                "detail": (
                    "Holiday dates must be within the academic session."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    existing_exact = InstitutionHoliday.objects.filter(
        institution=institution,
        academic_session=session,
        from_date=from_date,
        to_date=to_date,
    ).first()

    if existing_exact:
        if existing_exact.is_active:
            return Response(
                {
                    "detail": (
                        "This holiday already exists for the selected dates."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing_exact.name = name
        existing_exact.is_active = True
        existing_exact.save(
            update_fields=["name", "is_active", "updated_at"]
        )
        holiday = existing_exact
    else:
        overlapping = InstitutionHoliday.objects.filter(
            institution=institution,
            academic_session=session,
            is_active=True,
            from_date__lte=to_date,
            to_date__gte=from_date,
        ).exists()

        if overlapping:
            return Response(
                {
                    "detail": (
                        "This holiday date range overlaps "
                        "with an existing holiday."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        holiday = InstitutionHoliday.objects.create(
            institution=institution,
            academic_session=session,
            from_date=from_date,
            to_date=to_date,
            name=name,
            is_active=True,
        )


    return Response(
        {
            "id": holiday.id,
            "academic_session": holiday.academic_session_id,
            "academic_session_name": session.name,
            "from_date": holiday.from_date.isoformat(),
            "to_date": holiday.to_date.isoformat(),
            "total_days": holiday.total_days,
            "name": holiday.name,
            "is_active": holiday.is_active,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "PUT"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_department_settings(request, department_id):
    """Read department permissions for owners and assigned department admins; only owners may update."""
    institution, assigned_department, is_owner = get_institution_department_access(request)

    if institution is None:
        return Response(
            {"detail": "Institution access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    department = institution.departments.filter(
        id=department_id,
        is_active=True,
    ).first()

    if department is None:
        return Response(
            {"detail": "Department not found for this institution."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if not is_owner and (
        assigned_department is None
        or assigned_department.id != department_id
    ):
        return Response(
            {"detail": "Department access denied."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "PUT" and not is_owner:
        department_settings = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=department,
        ).first()

        if not (
            department_settings
            and department_settings.can_manage_attendance
            and "staff_in_time" in request.data
        ):
            return Response(
                {"detail": "You can only manage attendance time for your assigned department."},
                status=status.HTTP_403_FORBIDDEN,
            )

    permission_fields = (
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

    settings_obj, _ = InstitutionDepartmentSettings.objects.get_or_create(
        institution=institution,
        department=department,
    )

    if request.method == "PUT":
        supplied_fields = [
            field for field in permission_fields if field in request.data
        ]

        if not is_owner and supplied_fields:
            return Response(
                {"detail": "Department Admin cannot modify department permissions."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not supplied_fields and "staff_in_time" not in request.data:
            return Response(
                {"detail": "At least one department setting is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        for field in supplied_fields:
            if not isinstance(request.data[field], bool):
                return Response(
                    {"detail": f"{field} must be true or false."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        for field in supplied_fields:
            setattr(settings_obj, field, request.data[field])

        if "staff_in_time" in request.data:
            from datetime import datetime

            raw_time = request.data.get("staff_in_time")

            if raw_time in (None, ""):
                settings_obj.staff_in_time = None
            else:
                try:
                    settings_obj.staff_in_time = datetime.strptime(
                        raw_time,
                        "%H:%M",
                    ).time()
                except (TypeError, ValueError):
                    return Response(
                        {"detail": "staff_in_time must use HH:MM format or be empty to inherit the global default."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        if supplied_fields or "staff_in_time" in request.data:
            settings_obj.save()

    attendance_settings = InstitutionAttendanceSettings.objects.filter(
        institution=institution,
    ).first()

    global_staff_in_time = (
        attendance_settings.default_staff_in_time
        if attendance_settings
        else None
    )

    effective_staff_in_time = (
        settings_obj.staff_in_time or global_staff_in_time
    )

    return Response({
        "department_id": department.id,
        "department_name": department.name,
        **{field: getattr(settings_obj, field) for field in permission_fields},
        "staff_in_time": (
            settings_obj.staff_in_time.strftime("%H:%M")
            if settings_obj.staff_in_time
            else None
        ),
        "global_default_staff_in_time": (
            global_staff_in_time.strftime("%H:%M")
            if global_staff_in_time
            else None
        ),
        "effective_staff_in_time": (
            effective_staff_in_time.strftime("%H:%M")
            if effective_staff_in_time
            else None
        ),
        "updated_at": settings_obj.updated_at,
    })

@api_view(["GET", "POST", "PUT", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])

def institution_department_history(request, department_id):
    """List, create, update, or delete history records for a department."""
    from django.core.exceptions import ValidationError
    from django.utils.dateparse import parse_date

    institution, assigned_department, is_owner = get_institution_department_access(request)

    if institution is None:
        return Response(
            {"detail": "Institution access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    department = institution.departments.filter(
        id=department_id, is_active=True
    ).first()

    if department is None or (
        not is_owner
        and (assigned_department is None or assigned_department.id != department_id)
    ):
        return Response(
            {"detail": "Department not found or access denied."},
            status=status.HTTP_404_NOT_FOUND,
        )

    can_manage = is_owner
    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=department,
        ).first()
        can_manage = bool(settings_obj and settings_obj.can_manage_profile)

    if request.method in ("POST", "PUT", "DELETE") and not can_manage:
        return Response(
            {"detail": "You do not have permission to manage department history."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if request.method in ("PUT", "DELETE"):
        record_id = request.data.get("id") or request.query_params.get("id")
        if not record_id or not str(record_id).isdigit():
            return Response(
                {"detail": "A valid history record id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        record = InstitutionDepartmentHistory.objects.filter(
            id=int(record_id),
            institution=institution,
            department=department,
        ).first()

        if record is None:
            return Response(
                {"detail": "History record not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if request.method == "DELETE":
            if record.attachment:
                record.attachment.delete(save=False)
            record.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)

        if "event_date" in request.data:
            event_date = parse_date(str(request.data.get("event_date", "")))
            if not event_date:
                return Response(
                    {"detail": "A valid event_date (YYYY-MM-DD) is required."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            record.event_date = event_date

        if "title" in request.data:
            title = request.data.get("title")
            if not isinstance(title, str) or not title.strip():
                return Response(
                    {"detail": "title must not be empty."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            record.title = title.strip()

        if "description" in request.data:
            description = request.data.get("description")
            if not isinstance(description, str):
                return Response(
                    {"detail": "description must be a string."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            record.description = description

        uploaded_file = request.FILES.get("attachment")
        if uploaded_file:
            if record.attachment:
                record.attachment.delete(save=False)
            record.attachment = uploaded_file

        try:
            record.full_clean()
            record.save()
        except ValidationError as exc:
            return Response(
                {"detail": exc.message_dict if hasattr(exc, "message_dict") else exc.messages},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({
            "id": record.id,
            "department_id": department.id,
            "event_date": record.event_date,
            "title": record.title,
            "description": record.description,
            "attachment": request.build_absolute_uri(record.attachment.url) if record.attachment else None,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
        })

    if request.method == "POST":
        event_date = parse_date(str(request.data.get("event_date", "")))
        title = request.data.get("title")
        description = request.data.get("description", "")

        if not event_date:
            return Response(
                {"detail": "A valid event_date (YYYY-MM-DD) is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not isinstance(title, str) or not title.strip():
            return Response(
                {"detail": "title is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not isinstance(description, str):
            return Response(
                {"detail": "description must be a string."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        record = InstitutionDepartmentHistory(
            institution=institution,
            department=department,
            event_date=event_date,
            title=title.strip(),
            description=description,
        )
        uploaded_file = request.FILES.get("attachment")
        if uploaded_file:
            record.attachment = uploaded_file

        try:
            record.full_clean()
            record.save()
        except ValidationError as exc:
            return Response(
                {"detail": exc.message_dict if hasattr(exc, "message_dict") else exc.messages},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({
            "id": record.id,
            "department_id": department.id,
            "event_date": record.event_date,
            "title": record.title,
            "description": record.description,
            "attachment": request.build_absolute_uri(record.attachment.url) if record.attachment else None,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
        }, status=status.HTTP_201_CREATED)

    records = InstitutionDepartmentHistory.objects.filter(
        institution=institution,
        department=department,
    ).order_by("-event_date", "-created_at")

    return Response({
        "department_id": department.id,
        "department_name": department.name,
        "can_manage_history": can_manage,
        "results": [{
            "id": record.id,
            "event_date": record.event_date,
            "title": record.title,
            "description": record.description,
            "attachment": request.build_absolute_uri(record.attachment.url) if record.attachment else None,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
        } for record in records],
    })
@api_view(["GET", "PUT"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])

def institution_department_profile(request, department_id):
    """Read or update an institution-specific department profile."""
    from datetime import date

    institution, assigned_department, is_owner = get_institution_department_access(request)

    if institution is None:
        return Response({"detail": "Institution access required."}, status=status.HTTP_403_FORBIDDEN)

    department = institution.departments.filter(id=department_id, is_active=True).first()
    if department is None or (not is_owner and assigned_department.id != department_id):
        return Response({"detail": "Department not found or access denied."}, status=status.HTTP_404_NOT_FOUND)

    if request.method == "PUT":
        if not is_owner:
            settings_obj = InstitutionDepartmentSettings.objects.filter(
                institution=institution, department=department
            ).first()
            if not settings_obj or not settings_obj.can_manage_profile:
                return Response({"detail": "You do not have permission to edit this department profile."}, status=status.HTTP_403_FORBIDDEN)

        data = request.data
        has_description = "description" in data
        has_established_date = "established_date" in data

        if not has_description and not has_established_date:
            return Response(
                {"detail": "Provide description or established_date."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if has_established_date and not is_owner:
            existing_profile = InstitutionDepartmentProfile.objects.filter(
                institution=institution,
                department=department,
            ).first()
            if existing_profile and existing_profile.established_date is not None:
                return Response(
                    {"detail": "Only the institution owner can change an established date after it has been set."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if data.get("established_date") in (None, ""):
                return Response(
                    {"detail": "Department admins cannot clear an established date once set."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        if has_description and not isinstance(data["description"], str):
            return Response({"detail": "description must be a string."}, status=status.HTTP_400_BAD_REQUEST)

        established_date = None
        if has_established_date:
            raw_date = data.get("established_date")
            if raw_date not in (None, ""):
                if not isinstance(raw_date, str):
                    return Response({"detail": "established_date must be YYYY-MM-DD or empty."}, status=status.HTTP_400_BAD_REQUEST)
                try:
                    established_date = date.fromisoformat(raw_date)
                except ValueError:
                    return Response({"detail": "established_date must be a valid YYYY-MM-DD date."}, status=status.HTTP_400_BAD_REQUEST)

        profile, _ = InstitutionDepartmentProfile.objects.get_or_create(
            institution=institution, department=department
        )
        update_fields = []
        if has_description:
            profile.description = data["description"]
            update_fields.append("description")
        if has_established_date:
            profile.established_date = established_date
            update_fields.append("established_date")
        if update_fields:
            profile.save(update_fields=[*update_fields, "updated_at"])

    profile = InstitutionDepartmentProfile.objects.filter(
        institution=institution, department=department
    ).first()

    can_edit_description = is_owner
    if not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution,
            department=department,
        ).first()
        can_edit_description = bool(settings_obj and settings_obj.can_manage_profile)

    return Response({
        "department_id": department.id,
        "department_name": department.name,
        "description": profile.description if profile else "",
        "established_date": profile.established_date.isoformat() if profile and profile.established_date else "",
        "updated_at": profile.updated_at if profile else None,
        "can_edit_description": can_edit_description,
    })

FACILITY_DEFAULT_CATEGORIES = [
    "Laboratories",
    "Equipment & Instruments",
    "Classrooms & Academic Spaces",
    "Research & Learning Resources",
    "Safety & Support Facilities",
    "Student Facilities",
    "Staff & Faculty Facilities",
    "Sports & Recreation",
    "Accessibility Facilities",
    "Storage & Inventory",
    "Maintenance & Utilities",
    "Transport & Parking",
    "Digital & IT Infrastructure",
    "Library",
    "Workshops",
]


def _department_facility_access(request, department_id, write=False):
    institution, assigned_department, is_owner = get_institution_department_access(request)
    if institution is None:
        return None, None, Response(
            {"detail": "Institution access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    department = institution.departments.filter(
        id=department_id, is_active=True
    ).first()
    if department is None or (
        not is_owner and (
            assigned_department is None
            or assigned_department.id != department_id
        )
    ):
        return None, None, Response(
            {"detail": "Department not found or access denied."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if write and not is_owner:
        settings_obj = InstitutionDepartmentSettings.objects.filter(
            institution=institution, department=department
        ).first()
        if not settings_obj or not settings_obj.can_manage_profile:
            return None, None, Response(
                {"detail": "You do not have permission to manage department facilities."},
                status=status.HTTP_403_FORBIDDEN,
            )

    return institution, department, None


def _facility_category_data(category):
    return {
        "id": category.id,
        "name": category.name,
        "is_default": category.is_default,
        "is_active": category.is_active,
    }


def _facility_data(request, facility):
    return {
        "id": facility.id,
        "department_id": facility.department_id,
        "category": _facility_category_data(facility.category),
        "description": facility.description,
        "photos": [
            {
                "id": photo.id,
                "image": request.build_absolute_uri(photo.image.url),
            }
            for photo in facility.photos.all()
        ],
        "created_at": facility.created_at,
        "updated_at": facility.updated_at,
    }


@api_view(["GET", "POST", "PUT", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_department_facility_categories(request, department_id):
    institution, department, error = _department_facility_access(
        request, department_id, write=request.method != "GET"
    )
    if error:
        return error

    categories = InstitutionDepartmentFacilityCategory.objects.filter(
        institution=institution, department=department
    )

    if request.method == "GET":
        return Response([
            _facility_category_data(category)
            for category in categories.filter(is_active=True)
        ])

    if request.method == "POST":
        name = request.data.get("name")
        if not isinstance(name, str) or not name.strip():
            return Response(
                {"detail": "A category name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        category, created = InstitutionDepartmentFacilityCategory.objects.get_or_create(
            institution=institution,
            department=department,
            name=name.strip(),
            defaults={"is_default": False, "is_active": True},
        )
        if not created and not category.is_active:
            category.is_active = True
            category.save(update_fields=["is_active", "updated_at"])
        return Response(
            _facility_category_data(category),
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    category_id = request.data.get("id") or request.query_params.get("id")
    if not str(category_id or "").isdigit():
        return Response(
            {"detail": "A valid category id is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    category = categories.filter(id=int(category_id)).first()
    if category is None:
        return Response({"detail": "Category not found."}, status=status.HTTP_404_NOT_FOUND)

    if request.method == "PUT":
        name = request.data.get("name")
        if not isinstance(name, str) or not name.strip():
            return Response(
                {"detail": "A category name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        category.name = name.strip()
        try:
            category.save(update_fields=["name", "updated_at"])
        except IntegrityError:
            return Response(
                {"detail": "A category with this name already exists."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(_facility_category_data(category))

    if category.facilities.exists():
        return Response(
            {"detail": "This category is in use and cannot be deleted."},
            status=status.HTTP_409_CONFLICT,
        )
    category.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET", "POST", "PUT", "DELETE"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_department_facilities(request, department_id):
    institution, department, error = _department_facility_access(
        request, department_id, write=request.method != "GET"
    )
    if error:
        return error

    facilities = InstitutionDepartmentFacility.objects.filter(
        institution=institution, department=department
    ).select_related("category").prefetch_related("photos")

    if request.method == "GET":
        return Response([_facility_data(request, item) for item in facilities])

    if request.method == "POST":
        category_id = request.data.get("category_id") or request.data.get("category")
        category = InstitutionDepartmentFacilityCategory.objects.filter(
            id=category_id,
            institution=institution,
            department=department,
            is_active=True,
        ).first()
        if category is None:
            return Response(
                {"detail": "Select a valid active category."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        description = request.data.get("description", "")
        if not isinstance(description, str):
            return Response(
                {"detail": "Description must be text."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        facility = InstitutionDepartmentFacility.objects.create(
            institution=institution,
            department=department,
            category=category,
            description=description,
        )
        for uploaded_image in request.FILES.getlist("photos"):
            try:
                processed_image = process_image(uploaded_image, preset="editor")
            except ValueError as error:
                facility.delete()
                return Response(
                    {"detail": str(error)},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            photo = InstitutionDepartmentFacilityPhoto(facility=facility)
            photo.image.save(
                processed_image.name,
                processed_image,
                save=True,
            )
        return Response(
            _facility_data(request, facility),
            status=status.HTTP_201_CREATED,
        )

    facility_id = request.data.get("id") or request.query_params.get("id")
    if not str(facility_id or "").isdigit():
        return Response(
            {"detail": "A valid facility id is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    facility = facilities.filter(id=int(facility_id)).first()
    if facility is None:
        return Response(
            {"detail": "Facility not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "PUT":
        if "category_id" in request.data or "category" in request.data:
            category_id = request.data.get("category_id") or request.data.get("category")
            category = InstitutionDepartmentFacilityCategory.objects.filter(
                id=category_id,
                institution=institution,
                department=department,
                is_active=True,
            ).first()
            if category is None:
                return Response(
                    {"detail": "Select a valid active category."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            facility.category = category

        if "description" in request.data:
            description = request.data.get("description")
            if not isinstance(description, str):
                return Response(
                    {"detail": "Description must be text."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            facility.description = description
        facility.save()

        for uploaded_image in request.FILES.getlist("photos"):
            try:
                processed_image = process_image(uploaded_image, preset="editor")
            except ValueError as error:
                return Response(
                    {"detail": str(error)},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            photo = InstitutionDepartmentFacilityPhoto(facility=facility)
            photo.image.save(
                processed_image.name,
                processed_image,
                save=True,
            )
        return Response(_facility_data(request, facility))

    for photo in facility.photos.all():
        if photo.image:
            photo.image.delete(save=False)
        photo.delete()
    facility.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)



def _facility_social_author(identity):
    personal = getattr(identity, "personal_account", None)
    institution = getattr(identity, "institution_profile", None)
    return {
        "identity_id": identity.id,
        "username": (
            getattr(personal, "username", None)
            or getattr(identity, "user_id", "")
        ),
        "display_name": (
            getattr(personal, "display_name", "")
            or getattr(institution, "institution_name", "")
            or getattr(identity, "user_id", "")
        ),
    }


def _facility_social_comment_data(comment):
    return {
        "id": comment.id,
        "facility_id": comment.facility_id,
        "parent_id": comment.parent_id,
        "content": comment.content,
        "author": _facility_social_author(comment.identity),
        "created_at": comment.created_at,
        "updated_at": comment.updated_at,
        "replies": [
            _facility_social_comment_data(reply)
            for reply in comment.replies.select_related(
                "identity",
                "identity__personal_account",
                "identity__institution_profile",
            ).all()
        ],
    }


def _facility_social_summary(facility, identity):
    likes = InstitutionDepartmentFacilityLike.objects.filter(
        facility=facility
    )
    comments = InstitutionDepartmentFacilityComment.objects.filter(
        facility=facility
    )
    return {
        "facility_id": facility.id,
        "liked": likes.filter(identity=identity).exists(),
        "like_count": likes.count(),
        "share_count": InstitutionDepartmentFacilityShare.objects.filter(
            facility=facility
        ).count(),
        "comment_count": comments.count(),
        "top_level_comment_count": comments.filter(parent__isnull=True).count(),
    }


def _get_social_facility(department_id, facility_id):
    return InstitutionDepartmentFacility.objects.filter(
        department_id=department_id,
        id=facility_id,
        department__is_active=True,
    ).select_related(
        "category",
        "department",
        "institution",
    ).first()


@api_view(["GET"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_department_facility_social(request, department_id, facility_id):
    facility = _get_social_facility(department_id, facility_id)
    if facility is None:
        return Response({"detail": "Facility not found."}, status=status.HTTP_404_NOT_FOUND)
    return Response(_facility_social_summary(facility, request.user))


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_department_facility_like(request, department_id, facility_id):
    facility = _get_social_facility(department_id, facility_id)
    if facility is None:
        return Response({"detail": "Facility not found."}, status=status.HTTP_404_NOT_FOUND)

    like = InstitutionDepartmentFacilityLike.objects.filter(
        facility=facility,
        identity=request.user,
    ).first()
    if like:
        like.delete()
        liked = False
    else:
        InstitutionDepartmentFacilityLike.objects.get_or_create(
            facility=facility,
            identity=request.user,
        )
        liked = True

    result = _facility_social_summary(facility, request.user)
    result["liked"] = liked
    return Response(result)


@api_view(["POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_department_facility_share(request, department_id, facility_id):
    facility = _get_social_facility(department_id, facility_id)
    if facility is None:
        return Response({"detail": "Facility not found."}, status=status.HTTP_404_NOT_FOUND)

    InstitutionDepartmentFacilityShare.objects.create(
        facility=facility,
        identity=request.user,
    )
    return Response(_facility_social_summary(facility, request.user), status=status.HTTP_201_CREATED)


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def institution_department_facility_comments(request, department_id, facility_id):
    facility = _get_social_facility(department_id, facility_id)
    if facility is None:
        return Response({"detail": "Facility not found."}, status=status.HTTP_404_NOT_FOUND)

    comments = InstitutionDepartmentFacilityComment.objects.filter(
        facility=facility,
    ).select_related(
        "identity",
        "identity__personal_account",
        "identity__institution_profile",
    ).prefetch_related("replies")

    if request.method == "GET":
        roots = comments.filter(parent__isnull=True)
        return Response({
            "results": [_facility_social_comment_data(item) for item in roots],
            **_facility_social_summary(facility, request.user),
        })

    content = request.data.get("content")
    if not isinstance(content, str) or not content.strip():
        return Response({"detail": "Comment content is required."}, status=status.HTTP_400_BAD_REQUEST)

    parent_id = request.data.get("parent_id")
    parent = None
    if parent_id not in (None, ""):
        try:
            parent = InstitutionDepartmentFacilityComment.objects.get(
                id=int(parent_id),
                facility=facility,
            )
        except (InstitutionDepartmentFacilityComment.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Parent comment not found."}, status=status.HTTP_404_NOT_FOUND)

    comment = InstitutionDepartmentFacilityComment.objects.create(
        facility=facility,
        identity=request.user,
        parent=parent,
        content=content.strip(),
    )
    comment = InstitutionDepartmentFacilityComment.objects.select_related(
        "identity",
        "identity__personal_account",
        "identity__institution_profile",
    ).get(id=comment.id)

    return Response({
        "comment": _facility_social_comment_data(comment),
        **_facility_social_summary(facility, request.user),
    }, status=status.HTTP_201_CREATED)
