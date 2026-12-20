from django.db import transaction
from django.utils import timezone

from .models import (
    StudentAttendance,
    StudentAttendanceSnapshot,
    StudentEnrollment,
)


def _metrics_for_date(institution, selected_date):
    enrollments = StudentEnrollment.objects.filter(
        institution=institution, status=StudentEnrollment.STATUS_RUNNING
    ).select_related("student")
    metrics = {
        "total": enrollments.count(), "male": 0, "female": 0,
        "male_present": 0, "male_leave": 0,
        "female_present": 0, "female_leave": 0,
        "present": 0, "leave": 0, "absent": 0,
    }
    for enrollment in enrollments:
        gender = (enrollment.student.gender or "").strip().lower()
        if gender == "male":
            metrics["male"] += 1
        elif gender == "female":
            metrics["female"] += 1

    records = StudentAttendance.objects.filter(
        enrollment__in=enrollments, date=selected_date, status__in=["P", "A", "L"]
    ).select_related("enrollment__student")
    for record in records:
        gender = (record.enrollment.student.gender or "").strip().lower()
        if record.status == "P":
            metrics["present"] += 1
            if gender == "male": metrics["male_present"] += 1
            elif gender == "female": metrics["female_present"] += 1
        elif record.status == "L":
            metrics["leave"] += 1
            if gender == "male": metrics["male_leave"] += 1
            elif gender == "female": metrics["female_leave"] += 1
        elif record.status == "A":
            metrics["absent"] += 1
    return metrics


@transaction.atomic
def capture_student_attendance_snapshots(institution):
    """Upsert snapshots before integration is switched off; never delete source data."""
    running = StudentEnrollment.objects.filter(
        institution=institution, status=StudentEnrollment.STATUS_RUNNING
    )
    dates = set(
        StudentAttendance.objects.filter(enrollment__in=running)
        .values_list("date", flat=True).distinct()
    )
    dates.add(timezone.localdate())
    captured = 0
    for selected_date in sorted(dates):
        values = _metrics_for_date(institution, selected_date)
        StudentAttendanceSnapshot.objects.update_or_create(
            institution=institution, date=selected_date,
            defaults={**values, "manual_override": False},
        )
        captured += 1
    return captured
