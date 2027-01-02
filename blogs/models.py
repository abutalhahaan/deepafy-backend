from django.db import models
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType


class BlogCategory(models.Model):

    name = models.CharField(max_length=150)

    slug = models.SlugField(
        max_length=180,
        unique=True,
    )

    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
    )

    description = models.TextField(blank=True)

    sort_order = models.PositiveIntegerField(default=0)

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]

        verbose_name_plural = "Blog Categories"

        indexes = [
            models.Index(fields=["parent", "is_active"]),
        ]

    def __str__(self):
        return self.name


class Blog(models.Model):

    class Visibility(models.TextChoices):
        PUBLIC = "public", "Public"
        LOCAL = "local", "Local"
        ONLY_ME = "only_me", "Only Me"

    author = models.ForeignKey(
        "identity.PersonalAccount",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="blogs",
    )

    owner_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="blog_owners",
    )

    owner_object_id = models.PositiveBigIntegerField(
        null=True,
        blank=True,
    )

    owner = GenericForeignKey(
        "owner_content_type",
        "owner_object_id",
    )

    category = models.ForeignKey(
        BlogCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="blogs",
    )

    categories = models.ManyToManyField(
        BlogCategory,
        blank=True,
        related_name="categorized_blogs",
    )

    title = models.CharField(max_length=255)

    content = models.TextField()

    visibility = models.CharField(
        max_length=20,
        choices=Visibility.choices,
        default=Visibility.PUBLIC,
    )

    country = models.ForeignKey(
        "organization.Country",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="blogs",
    )

    countries = models.ManyToManyField(
        "organization.Country",
        blank=True,
        related_name="targeted_blogs",
    )

    location = models.ForeignKey(
        "organization.AdministrativeLocation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="blogs",
    )

    activity = models.OneToOneField(
        "activity.Activity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="blog",
    )

    is_published = models.BooleanField(default=False)

    scheduled_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    published_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["is_published", "scheduled_at"]),
            models.Index(fields=["author", "is_published"]),
            models.Index(fields=["visibility", "is_published"]),
        ]

    def __str__(self):
        return self.title


Blog.add_to_class(
    "cover_image",
    models.ForeignKey(
        "gallery.GalleryMedia",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="blog_covers",
    ),
)


class BlogMedia(models.Model):

    blog = models.ForeignKey(
        Blog,
        on_delete=models.CASCADE,
        related_name="media_items",
    )

    media = models.ForeignKey(
        "gallery.GalleryMedia",
        on_delete=models.CASCADE,
        related_name="blog_media_items",
    )

    position = models.PositiveIntegerField(
        default=0,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["position", "id"]

        constraints = [
            models.UniqueConstraint(
                fields=["blog", "media"],
                name="unique_blog_media",
            ),
        ]

        indexes = [
            models.Index(
                fields=["blog", "position"],
                name="blog_media_position_idx",
            ),
        ]

    def __str__(self):
        return f"{self.blog_id} - {self.media_id}"



class BlogPart(models.Model):

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SCHEDULED = "scheduled", "Scheduled"
        PUBLISHED = "published", "Published"

    blog = models.ForeignKey(
        Blog,
        on_delete=models.CASCADE,
        related_name="parts",
    )

    title = models.CharField(max_length=255)

    content = models.TextField(blank=True)

    position = models.PositiveIntegerField()

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )

    scheduled_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    published_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    gallery_media_items = models.ManyToManyField(
        "gallery.GalleryMedia",
        through="BlogPartMedia",
        related_name="blog_part_attachments",
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["position", "id"]

        constraints = [
            models.UniqueConstraint(
                fields=["blog", "position"],
                name="unique_blog_part_position",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status="scheduled", scheduled_at__isnull=False)
                    | ~models.Q(status="scheduled")
                ),
                name="blog_part_schedule_required",
            ),
        ]

        indexes = [
            models.Index(
                fields=["status", "scheduled_at"],
                name="blog_part_schedule_idx",
            ),
        ]

    def __str__(self):
        return f"{self.blog.title} - Part {self.position}"


class BlogPartMedia(models.Model):
    part = models.ForeignKey(
        "blogs.BlogPart",
        on_delete=models.CASCADE,
        related_name="media_links",
    )
    media = models.ForeignKey(
        "gallery.GalleryMedia",
        on_delete=models.CASCADE,
        related_name="blog_part_links",
    )
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["part", "media"],
                name="blog_part_unique_media",
            ),
            models.UniqueConstraint(
                fields=["part", "position"],
                name="blog_part_unique_position",
            ),
        ]
