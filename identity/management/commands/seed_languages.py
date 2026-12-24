import pycountry

from django.core.management.base import BaseCommand
from django.db import transaction

from identity.models import Language


class Command(BaseCommand):
    help = "Seed the global language catalog from ISO 639."

    @transaction.atomic
    def handle(self, *args, **options):
        created = 0
        existing = 0

        entries = sorted(
            pycountry.languages,
            key=lambda item: getattr(item, "name", "").casefold(),
        )

        for item in entries:
            name = getattr(item, "name", "").strip()
            code = (
                getattr(item, "alpha_2", None)
                or getattr(item, "alpha_3", None)
            )

            if not name or not code:
                continue

            language = Language.objects.filter(name__iexact=name).first()

            if language:
                if not language.is_active:
                    language.is_active = True
                    language.save(update_fields=["is_active", "updated_at"])
                existing += 1
                continue

            if Language.objects.filter(code__iexact=code).exists():
                existing += 1
                continue

            Language.objects.create(name=name, code=code)
            created += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Language catalog seeded. Created: {created}, "
                f"Existing: {existing}"
            )
        )
