from django.core.management.base import BaseCommand, CommandError
from django.utils.text import slugify
from django.db import transaction
from blogs.data.category_seed import CATEGORY_SEED

from blogs.models import BlogCategory


class Command(BaseCommand):
    help = "Manage Blog categories and subcategories"

    def add_arguments(self, parser):
        parser.add_argument(
            "action",
            choices=["add", "list", "rename", "activate", "deactivate", "seed"],
        )

        parser.add_argument("--name")
        parser.add_argument("--slug")
        parser.add_argument("--parent")
        parser.add_argument("--order", type=int, default=0)
        parser.add_argument("--description", default="")

    def handle(self, *args, **options):
        action = options["action"]
        slug = options["slug"]

        if action == "seed":
            self.seed_categories()
            return

        if action == "list":
            categories = BlogCategory.objects.select_related("parent")

            for category in categories:
                parent = (
                    category.parent.name
                    if category.parent_id
                    else "-"
                )

                status = (
                    "Active"
                    if category.is_active
                    else "Inactive"
                )

                self.stdout.write(
                    f"{category.id} | {category.name} | "
                    f"{category.slug} | Parent: {parent} | {status}"
                )

            return

        if action == "add":
            name = options["name"]

            if not name:
                raise CommandError("--name is required.")

            slug = slug or slugify(name)

            if not slug:
                raise CommandError("--slug is required.")

            parent = None

            if options["parent"]:
                parent = BlogCategory.objects.filter(
                    slug=options["parent"],
                    is_active=True,
                ).first()

                if parent is None:
                    raise CommandError("Active parent category not found.")

            if BlogCategory.objects.filter(slug=slug).exists():
                raise CommandError("Category slug already exists.")

            category = BlogCategory.objects.create(
                name=name,
                slug=slug,
                parent=parent,
                sort_order=options["order"],
                description=options["description"],
            )

            self.stdout.write(
                self.style.SUCCESS(
                    f"Created: {category.name} ({category.slug})"
                )
            )

            return

        if not slug:
            raise CommandError("--slug is required.")

        category = BlogCategory.objects.filter(slug=slug).first()

        if category is None:
            raise CommandError("Category not found.")

        if action == "rename":
            if not options["name"]:
                raise CommandError("--name is required.")

            category.name = options["name"]
            category.save(update_fields=["name", "updated_at"])

        elif action == "activate":
            if category.parent_id and not category.parent.is_active:
                raise CommandError("Parent category is inactive.")

            category.is_active = True
            category.save(update_fields=["is_active", "updated_at"])

        elif action == "deactivate":
            if category.children.filter(is_active=True).exists():
                raise CommandError(
                    "Deactivate active subcategories first."
                )

            category.is_active = False
            category.save(update_fields=["is_active", "updated_at"])

        self.stdout.write(
            self.style.SUCCESS(f"Updated: {category.name}")
        )


    @transaction.atomic
    def seed_categories(self):
        created = 0
        updated = 0
        roots = {}
        desired = {}

        names = [
            name
            for parent, children in CATEGORY_SEED.items()
            for name in [parent, *children]
        ]

        if len(names) != len(set(names)):
            raise CommandError("Duplicate name in seed data.")

        for order, name in enumerate(CATEGORY_SEED, start=1):
            slug = slugify(name)
            obj = BlogCategory.objects.filter(slug=slug).first()

            if obj is None:
                obj = BlogCategory.objects.create(
                    name=name,
                    slug=slug,
                    parent=None,
                    sort_order=order,
                    is_active=True,
                )
                created += 1
            else:
                if obj.name != name:
                    raise CommandError(
                        f"Slug conflict: {slug} ({obj.name})"
                    )

                if (
                    obj.parent_id is not None
                    or obj.sort_order != order
                    or not obj.is_active
                ):
                    obj.parent = None
                    obj.sort_order = order
                    obj.is_active = True
                    obj.save(update_fields=[
                        "parent", "sort_order",
                        "is_active", "updated_at",
                    ])
                    updated += 1

            roots[name] = obj

        for parent_name, children in CATEGORY_SEED.items():
            parent = roots[parent_name]

            for order, name in enumerate(children, start=1):
                slug = slugify(name)
                obj = BlogCategory.objects.filter(slug=slug).first()

                if obj is None:
                    obj = BlogCategory.objects.create(
                        name=name,
                        slug=slug,
                        parent=parent,
                        sort_order=order,
                        is_active=True,
                    )
                    created += 1
                else:
                    if obj.name != name:
                        raise CommandError(
                            f"Slug conflict: {slug} ({obj.name})"
                        )

                    if (
                        obj.parent_id != parent.id
                        or obj.sort_order != order
                        or not obj.is_active
                    ):
                        obj.parent = parent
                        obj.sort_order = order
                        obj.is_active = True
                        obj.save(update_fields=[
                            "parent", "sort_order",
                            "is_active", "updated_at",
                        ])
                        updated += 1

                desired[obj.id] = parent.id

        # Flatten existing descendants without deleting records.
        for obj in BlogCategory.objects.exclude(
            parent=None
        ).select_related("parent__parent"):
            if obj.id in desired:
                continue

            parent = obj.parent

            while parent.parent_id:
                parent = parent.parent

            if obj.parent_id != parent.id:
                obj.parent = parent
                obj.save(update_fields=["parent", "updated_at"])
                updated += 1

        self.stdout.write(self.style.SUCCESS(
            f"Created: {created}, Updated: {updated}"
        ))
        self.stdout.write(self.style.SUCCESS(
            f"Root categories: {BlogCategory.objects.filter(parent=None).count()}"
        ))
        self.stdout.write(self.style.SUCCESS(
            f"Total categories: {BlogCategory.objects.count()}"
        ))
