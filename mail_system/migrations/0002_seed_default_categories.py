from django.db import migrations


CATEGORIES = [
    {
        "code": "security",
        "name": "Security",
        "description": "Login alerts, OTP, password reset and security notifications.",
        "sender_name": "Deepafy Security",
        "sender_email": "security@deepafy.com",
    },
    {
        "code": "help-support",
        "name": "Help & Support",
        "description": "Support tickets, help requests and complaint responses.",
        "sender_name": "Deepafy Support",
        "sender_email": "help@deepafy.com",
    },
    {
        "code": "account-identity",
        "name": "Account & Identity",
        "description": "Registration, email verification and account approvals.",
        "sender_name": "Deepafy Accounts",
        "sender_email": "account@deepafy.com",
    },
    {
        "code": "notifications",
        "name": "Notifications",
        "description": "Connections, followers, messages and project notifications.",
        "sender_name": "Deepafy Notifications",
        "sender_email": "notifications@deepafy.com",
    },
    {
        "code": "marketing",
        "name": "Marketing",
        "description": "Product updates, offers, campaigns and newsletters.",
        "sender_name": "Deepafy",
        "sender_email": "marketing@deepafy.com",
    },
    {
        "code": "billing-finance",
        "name": "Billing & Finance",
        "description": "Payments, invoices, subscriptions and refunds.",
        "sender_name": "Deepafy Billing",
        "sender_email": "billing@deepafy.com",
    },
    {
        "code": "business-partnership",
        "name": "Business & Partnership",
        "description": "Factory onboarding, suppliers and business partnerships.",
        "sender_name": "Deepafy Business",
        "sender_email": "business@deepafy.com",
    },
]


def seed_categories(apps, schema_editor):
    MailCategory = apps.get_model("mail_system", "MailCategory")

    for category in CATEGORIES:
        MailCategory.objects.get_or_create(
            code=category["code"],
            defaults=category,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("mail_system", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            seed_categories,
            migrations.RunPython.noop,
        ),
    ]
