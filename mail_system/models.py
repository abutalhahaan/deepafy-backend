from django.db import models
from django.utils import timezone


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SMTPProvider(TimeStampedModel):
    name = models.CharField(max_length=120, unique=True)
    host = models.CharField(max_length=255)
    port = models.PositiveIntegerField(default=587)
    username = models.CharField(max_length=255, blank=True)
    encrypted_password = models.TextField(blank=True)
    use_tls = models.BooleanField(default=True)
    use_ssl = models.BooleanField(default=False)
    timeout_seconds = models.PositiveIntegerField(default=20)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "SMTP Provider"
        verbose_name_plural = "SMTP Providers"

    def __str__(self):
        return self.name


class MailCategory(TimeStampedModel):
    code = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    sender_name = models.CharField(max_length=150, blank=True)
    sender_email = models.EmailField(blank=True)
    reply_to_email = models.EmailField(blank=True)
    allow_replies = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "Mail Category"
        verbose_name_plural = "Mail Categories"

    def __str__(self):
        return self.name


class MailTemplate(TimeStampedModel):
    category = models.ForeignKey(
        MailCategory,
        on_delete=models.PROTECT,
        related_name="templates",
    )
    template_key = models.SlugField(max_length=100, unique=True)
    name = models.CharField(max_length=180)
    subject = models.CharField(max_length=255)
    text_body = models.TextField(blank=True)
    html_body = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("category__name", "name")
        verbose_name = "Mail Template"
        verbose_name_plural = "Mail Templates"

    def __str__(self):
        return self.name


class MailSystemSetting(TimeStampedModel):
    is_enabled = models.BooleanField(default=True)
    default_provider = models.ForeignKey(
        SMTPProvider,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="default_for_settings",
    )
    default_sender_name = models.CharField(
        max_length=150,
        blank=True,
    )
    default_sender_email = models.EmailField(blank=True)
    default_no_reply_email = models.EmailField(blank=True)
    default_reply_to_email = models.EmailField(blank=True)

    class Meta:
        verbose_name = "Mail System Setting"
        verbose_name_plural = "Mail System Settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Mail System Settings cannot be deleted.")

    def __str__(self):
        return "Global Mail System Settings"


class MailLog(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    category = models.ForeignKey(
        MailCategory,
        on_delete=models.SET_NULL,
        null=True,
        related_name="mail_logs",
    )
    template = models.ForeignKey(
        MailTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mail_logs",
    )
    recipient = models.EmailField()
    subject = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    provider_name = models.CharField(max_length=120, blank=True)
    error_message = models.TextField(blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Mail Log"
        verbose_name_plural = "Mail Logs"
        indexes = [
            models.Index(fields=["status", "-created_at"]),
            models.Index(fields=["category", "-created_at"]),
        ]

    def mark_sent(self, provider_name=""):
        self.status = self.Status.SENT
        self.provider_name = provider_name
        self.sent_at = timezone.now()
        self.error_message = ""
        self.save(update_fields=[
            "status",
            "provider_name",
            "sent_at",
            "error_message",
            "updated_at",
        ])

    def mark_failed(self, error_message=""):
        self.status = self.Status.FAILED
        self.error_message = error_message
        self.save(update_fields=[
            "status",
            "error_message",
            "updated_at",
        ])

    def __str__(self):
        return f"{self.recipient} - {self.status}"


class MailAdminPermission(TimeStampedModel):
    class PermissionCode(models.TextChoices):
        SMTP_MANAGE = "smtp_manage", "SMTP Management"
        CATEGORY_MANAGE = "category_manage", "Category Management"
        TEMPLATE_MANAGE = "template_manage", "Template Management"
        SETTINGS_MANAGE = "settings_manage", "Global Settings Management"
        LOG_VIEW = "log_view", "Mail Log View"

    user = models.ForeignKey(
        "identity.UserIdentity",
        on_delete=models.CASCADE,
        related_name="mail_admin_permissions",
    )
    permission = models.CharField(
        max_length=40,
        choices=PermissionCode.choices,
    )
    is_active = models.BooleanField(default=True)
    granted_by = models.ForeignKey(
        "identity.UserIdentity",
        on_delete=models.SET_NULL,
        null=True,
        related_name="granted_mail_permissions",
    )
    granted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("user__email", "permission")
        verbose_name = "Mail Admin Permission"
        verbose_name_plural = "Mail Admin Permissions"
        constraints = [
            models.UniqueConstraint(
                fields=("user", "permission"),
                name="unique_mail_admin_user_permission",
            ),
        ]

    def __str__(self):
        return f"{self.user.email} - {self.get_permission_display()}"


class MailAdminPermissionAudit(models.Model):
    class Action(models.TextChoices):
        GRANTED = "granted", "Granted"
        REVOKED = "revoked", "Revoked"

    actor = models.ForeignKey(
        "identity.UserIdentity",
        on_delete=models.SET_NULL,
        null=True,
        related_name="mail_permission_audit_actions",
    )
    target_user = models.ForeignKey(
        "identity.UserIdentity",
        on_delete=models.SET_NULL,
        null=True,
        related_name="mail_permission_audit_records",
    )
    target_email = models.EmailField()
    permission = models.CharField(
        max_length=40,
        choices=MailAdminPermission.PermissionCode.choices,
    )
    action = models.CharField(
        max_length=10,
        choices=Action.choices,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Mail Permission Audit"
        verbose_name_plural = "Mail Permission Audit History"

    def __str__(self):
        return f"{self.target_email} - {self.permission} - {self.action}"
