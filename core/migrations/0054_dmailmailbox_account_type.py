from django.db import migrations, models


def backfill_mailbox_account_type(apps, schema_editor):
    DmailMailbox = apps.get_model("core", "DmailMailbox")
    AccountType = apps.get_model("identity", "AccountType")

    db_alias = schema_editor.connection.alias

    mailboxes = (
        DmailMailbox.objects.using(db_alias)
        .select_related("dmail")
        .order_by("id")
    )

    for mailbox in mailboxes.iterator():
        dmail = mailbox.dmail

        if mailbox.user_id == dmail.sender_id:
            mailbox.account_type = dmail.account_type

        elif mailbox.user_id == dmail.receiver_id:
            receiver_types = list(
                AccountType.objects.using(db_alias)
                .filter(
                    identity_id=mailbox.user_id,
                    is_active=True,
                )
                .values_list("account_type", flat=True)
            )

            if dmail.account_type in receiver_types:
                mailbox.account_type = dmail.account_type

            elif len(receiver_types) == 1:
                mailbox.account_type = receiver_types[0]

            else:
                raise RuntimeError(
                    "Cannot safely determine D-Mail receiver mailbox "
                    f"account type. Mailbox ID={mailbox.id}, "
                    f"Identity ID={mailbox.user_id}, "
                    f"Sender account type={dmail.account_type}, "
                    f"Receiver account types={receiver_types}"
                )

        else:
            raise RuntimeError(
                "D-Mail mailbox owner is not a message participant. "
                f"Mailbox ID={mailbox.id}, Dmail ID={dmail.id}"
            )

        mailbox.save(
            using=db_alias,
            update_fields=["account_type"],
        )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0053_userfontpreference_selected_language_and_more"),
        ("identity", "0043_account_based_relationships"),
    ]

    operations = [
        migrations.AddField(
            model_name="dmailmailbox",
            name="account_type",
            field=models.CharField(
                blank=True,
                choices=[
                    ("personal", "Personal"),
                    ("professional", "Professional"),
                    ("company", "Company"),
                    ("institution", "Institution"),
                ],
                max_length=20,
                null=True,
            ),
        ),
        migrations.RunPython(
            backfill_mailbox_account_type,
            migrations.RunPython.noop,
        ),
    ]
