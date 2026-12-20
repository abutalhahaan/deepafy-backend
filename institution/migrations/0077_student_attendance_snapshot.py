from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("institution", "0076_institutionattendancesettings_staff_attendance_enabled_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="StudentAttendanceSnapshot",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date", models.DateField()),
                ("total", models.PositiveIntegerField(default=0)),
                ("male", models.PositiveIntegerField(default=0)),
                ("female", models.PositiveIntegerField(default=0)),
                ("male_present", models.PositiveIntegerField(default=0)),
                ("male_leave", models.PositiveIntegerField(default=0)),
                ("female_present", models.PositiveIntegerField(default=0)),
                ("female_leave", models.PositiveIntegerField(default=0)),
                ("present", models.PositiveIntegerField(default=0)),
                ("leave", models.PositiveIntegerField(default=0)),
                ("absent", models.PositiveIntegerField(default=0)),
                ("manual_override", models.BooleanField(default=False)),
                ("captured_at", models.DateTimeField(auto_now=True)),
                ("institution", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="student_attendance_snapshots", to="institution.institutionprofile")),
            ],
            options={"ordering": ["-date"]},
        ),
        migrations.AddConstraint(
            model_name="studentattendancesnapshot",
            constraint=models.UniqueConstraint(fields=("institution", "date"), name="unique_student_attendance_snapshot_date"),
        ),
        migrations.AddIndex(
            model_name="studentattendancesnapshot",
            index=models.Index(fields=["institution", "date"], name="student_snapshot_inst_date_idx"),
        ),
    ]
