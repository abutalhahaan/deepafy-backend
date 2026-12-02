from django import forms
from django.contrib.auth import get_user_model

from .models import MailAdminPermission


User = get_user_model()


class MailAdminPermissionForm(forms.ModelForm):
    note = forms.CharField(
        required=False,
        max_length=255,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Optional reason for granting this permission.",
    )

    class Meta:
        model = MailAdminPermission
        fields = ("user", "permission")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["user"].queryset = User.objects.filter(
            is_active=True,
            is_staff=True,
            is_superuser=False,
        ).order_by("email")

    def validate_unique(self):
        pass

    def validate_constraints(self):
        pass
