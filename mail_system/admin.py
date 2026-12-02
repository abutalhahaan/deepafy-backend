from django.contrib import admin, messages

from .forms import SMTPProviderAdminForm
from .permission_forms import MailAdminPermissionForm
from .services.smtp import test_smtp_connection
from .services.permissions import (
    has_mail_admin_permission,
    grant_mail_admin_permission,
    revoke_mail_admin_permission,
)

from .models import (
    SMTPProvider,
    MailCategory,
    MailTemplate,
    MailSystemSetting,
    MailLog,
    MailAdminPermission,
    MailAdminPermissionAudit,
)


class MailPermissionAdminMixin:
    permission_code = None

    def has_mail_access(self, request):
        return has_mail_admin_permission(
            request.user,
            self.permission_code,
        )

    def has_module_permission(self, request):
        return self.has_mail_access(request)

    def has_view_permission(self, request, obj=None):
        return self.has_mail_access(request)

    def has_add_permission(self, request):
        return self.has_mail_access(request)

    def has_change_permission(self, request, obj=None):
        return self.has_mail_access(request)

    def has_delete_permission(self, request, obj=None):
        return self.has_mail_access(request)


@admin.register(SMTPProvider)
class SMTPProviderAdmin(MailPermissionAdminMixin, admin.ModelAdmin):
    permission_code = "smtp_manage"
    form = SMTPProviderAdminForm
    actions = ("test_connection",)

    @admin.action(
        description="Test SMTP connection",
        permissions=["change"],
    )
    def test_connection(self, request, queryset):
        for provider in queryset:
            success, detail = test_smtp_connection(provider)
            level = messages.SUCCESS if success else messages.ERROR
            self.message_user(
                request,
                f"{provider.name}: {detail}",
                level=level,
            )

    list_display = (
        "name",
        "host",
        "port",
        "use_tls",
        "use_ssl",
        "is_active",
    )
    list_filter = ("is_active", "use_tls", "use_ssl")
    search_fields = ("name", "host", "username")
    exclude = ("encrypted_password",)


@admin.register(MailCategory)
class MailCategoryAdmin(MailPermissionAdminMixin, admin.ModelAdmin):
    permission_code = "category_manage"

    list_display = (
        "name",
        "code",
        "sender_email",
        "reply_to_email",
        "allow_replies",
        "is_active",
    )
    list_filter = ("is_active", "allow_replies")
    search_fields = ("name", "code", "sender_email")


@admin.register(MailTemplate)
class MailTemplateAdmin(MailPermissionAdminMixin, admin.ModelAdmin):
    permission_code = "template_manage"

    list_display = (
        "name",
        "template_key",
        "category",
        "is_active",
        "updated_at",
    )
    list_filter = ("category", "is_active")
    search_fields = ("name", "template_key", "subject")


@admin.register(MailSystemSetting)
class MailSystemSettingAdmin(MailPermissionAdminMixin, admin.ModelAdmin):
    permission_code = "settings_manage"

    list_display = (
        "is_enabled",
        "default_provider",
        "default_sender_email",
        "default_reply_to_email",
        "default_no_reply_email",
        "updated_at",
    )

    def has_add_permission(self, request):
        return (
            self.has_mail_access(request)
            and not MailSystemSetting.objects.exists()
        )

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MailLog)
class MailLogAdmin(MailPermissionAdminMixin, admin.ModelAdmin):
    permission_code = "log_view"

    list_display = (
        "recipient",
        "category",
        "subject",
        "status",
        "provider_name",
        "attempt_count",
        "created_at",
        "sent_at",
    )
    list_filter = ("status", "category", "created_at")
    search_fields = ("recipient", "subject")
    readonly_fields = (
        "category",
        "template",
        "recipient",
        "subject",
        "status",
        "provider_name",
        "error_message",
        "attempt_count",
        "sent_at",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MailAdminPermission)
class MailAdminPermissionAdmin(admin.ModelAdmin):
    form = MailAdminPermissionForm
    list_display = (
        "user",
        "permission",
        "is_active",
        "granted_by",
        "granted_at",
    )
    list_filter = ("permission", "is_active")
    search_fields = ("user__email", "granted_by__email")
    actions = ("revoke_selected_permissions",)

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj:
            return (
                "user",
                "permission",
                "is_active",
                "granted_by",
                "granted_at",
            )
        return ()

    def save_model(self, request, obj, form, change):
        if change:
            return

        permission_obj = grant_mail_admin_permission(
            actor=request.user,
            target_user=obj.user,
            permission=obj.permission,
            note=form.cleaned_data.get("note", ""),
        )

        obj.pk = permission_obj.pk

        self.message_user(
            request,
            "Mail permission granted successfully.",
            level=messages.SUCCESS,
        )

    @admin.action(description="Revoke selected mail permissions")
    def revoke_selected_permissions(self, request, queryset):
        revoked_count = 0

        for permission_obj in queryset:
            if revoke_mail_admin_permission(
                actor=request.user,
                target_user=permission_obj.user,
                permission=permission_obj.permission,
                note="Revoked from Django Admin.",
            ):
                revoked_count += 1

        self.message_user(
            request,
            f"{revoked_count} permission(s) revoked.",
            level=messages.SUCCESS,
        )


@admin.register(MailAdminPermissionAudit)
class MailAdminPermissionAuditAdmin(admin.ModelAdmin):
    list_display = (
        "target_email",
        "permission",
        "action",
        "actor",
        "created_at",
        "note",
    )
    list_filter = ("permission", "action", "created_at")
    search_fields = ("target_email", "actor__email")
    readonly_fields = (
        "actor",
        "target_user",
        "target_email",
        "permission",
        "action",
        "created_at",
        "note",
    )

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
