import django.db.models.deletion
from django.db import migrations, models


def backfill_account_type(apps, schema_editor):
    ActivityAppearance = apps.get_model("activity", "ActivityAppearance")
    AccountType = apps.get_model("identity", "AccountType")

    for appearance in ActivityAppearance.objects.all().iterator():
        if not appearance.personal_account_id:
            raise RuntimeError(
                f"ActivityAppearance {appearance.pk} has no legacy PersonalAccount."
            )

        personal_account = appearance.personal_account
        account_type = AccountType.objects.filter(
            identity_id=personal_account.identity_id,
            account_type="personal",
        ).first()

        if account_type is None:
            raise RuntimeError(
                f"No Personal AccountType found for identity "
                f"{personal_account.identity_id}."
            )

        appearance.account_type_id = account_type.pk
        appearance.save(update_fields=["account_type"])


class Migration(migrations.Migration):

    dependencies = [
        ("activity", "0014_activity_shared_from_and_more"),
        ("identity", "0042_passwordresetotp_trusted_location_verified_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="activityappearance",
            name="account_type",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="activity_appearance",
                to="identity.accounttype",
            ),
        ),
        migrations.RunPython(
            backfill_account_type,
            migrations.RunPython.noop,
        ),
    ]
