from django.db import models
from django.db.models import Q
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from identity.models import AccountType, PersonalAccount, UserIdentity


class Activity(models.Model):
    class ActivityCategory(models.TextChoices):
        PERSONAL = "personal", "Personal"
        PROFESSIONAL = "professional", "Professional"
        BUSINESS = "business", "Business / Company"
        EDUCATION = "education", "Education"

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="activities",
        null=True,
        blank=True,
    )

    institution = models.ForeignKey(
        "institution.InstitutionProfile",
        on_delete=models.CASCADE,
        related_name="activities",
        null=True,
        blank=True,
    )

    publisher_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="activity_publishers",
    )
    publisher_object_id = models.CharField(max_length=64, null=True, blank=True)
    publisher = GenericForeignKey("publisher_content_type", "publisher_object_id")

    created_by = models.ForeignKey(
        UserIdentity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_activities",
    )

    gallery_media = models.ForeignKey(
        "gallery.GalleryMedia",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="activities",
    )

    gallery_media_items = models.ManyToManyField(
        "gallery.GalleryMedia",
        blank=True,
        related_name="multi_activities",
    )

    shared_from = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="shares",
    )

    category = models.CharField(
        max_length=30,
        choices=ActivityCategory.choices,
    )

    activity_type = models.CharField(
        max_length=100,
    )

    content = models.TextField(
        blank=True,
    )

    is_published = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    scheduled_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    published_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["is_published", "scheduled_at"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "shared_from",
                    "publisher_content_type",
                    "publisher_object_id",
                ],
                condition=Q(shared_from__isnull=False),
                name="unique_activity_account_share",
            )
        ]

    def __str__(self):
        return f"{self.personal_account} - {self.activity_type}"

class ActivityLike(models.Model):
    activity = models.ForeignKey(
        Activity,
        on_delete=models.CASCADE,
        related_name="likes",
    )

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="activity_likes",
        null=True,
        blank=True,
    )

    actor_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="activity_like_actors",
    )
    actor_object_id = models.CharField(max_length=64, null=True, blank=True)
    actor = GenericForeignKey("actor_content_type", "actor_object_id")

    created_by = models.ForeignKey(
        UserIdentity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_activity_likes",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["activity", "actor_content_type", "actor_object_id"],
                name="unique_activity_actor_like",
            )
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.personal_account} liked Activity #{self.activity_id}"

class ActivityComment(models.Model):
    activity = models.ForeignKey(
        Activity,
        on_delete=models.CASCADE,
        related_name="comments",
    )

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="activity_comments",
        null=True,
        blank=True,
    )

    institution = models.ForeignKey(
        "institution.InstitutionProfile",
        on_delete=models.CASCADE,
        related_name="activity_comments",
        null=True,
        blank=True,
    )

    actor_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="activity_comment_actors",
    )
    actor_object_id = models.CharField(max_length=64, null=True, blank=True)
    actor = GenericForeignKey("actor_content_type", "actor_object_id")

    created_by = models.ForeignKey(
        UserIdentity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_activity_comments",
    )

    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="replies",
    )

    content = models.TextField(
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.personal_account} commented on Activity #{self.activity_id}"

class ActivityAppearance(models.Model):
    account_type = models.OneToOneField(
        AccountType,
        on_delete=models.CASCADE,
        related_name="activity_appearance",
    )

    personal_account = models.OneToOneField(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="legacy_activity_appearance",
        null=True,
        blank=True,
    )

    background_color = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        default=None,
    )

    wallpaper = models.ImageField(
        upload_to="activity_wallpapers/",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    def __str__(self):
        return f"Activity Appearance - {self.account_type or self.personal_account}"

class ActivityDefaultAppearance(models.Model):
    singleton_key = models.PositiveSmallIntegerField(
        default=1,
        unique=True,
        editable=False,
    )

    background_color = models.CharField(
        max_length=20,
        default="#F5F8FC",
    )

    wallpaper = models.ImageField(
        upload_to="activity_default_wallpapers/",
        null=True,
        blank=True,
    )

    is_enabled = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    def __str__(self):
        return "Activity Default Appearance"


class ActivitySave(models.Model):
    actor_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        related_name="central_save_actors",
    )
    actor_object_id = models.CharField(max_length=64)
    actor = GenericForeignKey(
        "actor_content_type",
        "actor_object_id",
    )

    target_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        related_name="central_save_targets",
    )
    target_object_id = models.CharField(max_length=64)
    target = GenericForeignKey(
        "target_content_type",
        "target_object_id",
    )

    created_by = models.ForeignKey(
        UserIdentity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_central_saves",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "actor_content_type",
                    "actor_object_id",
                    "target_content_type",
                    "target_object_id",
                ],
                name="unique_central_account_save",
            )
        ]
        indexes = [
            models.Index(
                fields=[
                    "actor_content_type",
                    "actor_object_id",
                    "-created_at",
                ],
                name="central_save_account_idx",
            )
        ]



class ActivityPart(models.Model):

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SCHEDULED = "scheduled", "Scheduled"
        PUBLISHED = "published", "Published"

    activity = models.ForeignKey(
        Activity,
        on_delete=models.CASCADE,
        related_name="parts",
    )

    blog_part = models.OneToOneField(
        "blogs.BlogPart",
        on_delete=models.SET_NULL,
        related_name="shared_activity_part",
        null=True,
        blank=True,
    )

    title = models.CharField(
        max_length=255,
        blank=True,
    )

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
        through="ActivityPartMedia",
        related_name="activity_part_attachments",
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["position", "id"]

        constraints = [
            models.UniqueConstraint(
                fields=["activity", "position"],
                name="unique_activity_part_position",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status="scheduled", scheduled_at__isnull=False)
                    | ~models.Q(status="scheduled")
                ),
                name="activity_part_schedule_required",
            ),
        ]

        indexes = [
            models.Index(
                fields=["status", "scheduled_at"],
                name="activity_part_schedule_idx",
            ),
        ]

    def __str__(self):
        return f"Activity {self.activity_id} - Part {self.position}"


class ActivityPartMedia(models.Model):
    part = models.ForeignKey(
        "activity.ActivityPart",
        on_delete=models.CASCADE,
        related_name="media_links",
    )
    media = models.ForeignKey(
        "gallery.GalleryMedia",
        on_delete=models.CASCADE,
        related_name="activity_part_links",
    )
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["part", "media"],
                name="activity_part_unique_media",
            ),
            models.UniqueConstraint(
                fields=["part", "position"],
                name="activity_part_unique_position",
            ),
        ]
