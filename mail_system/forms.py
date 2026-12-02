from django import forms

from .models import SMTPProvider
from .services.encryption import encrypt_smtp_password


class SMTPProviderAdminForm(forms.ModelForm):
    password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(
            render_value=False,
            attrs={"autocomplete": "new-password"},
        ),
        help_text="Leave blank to keep the existing password.",
    )

    class Meta:
        model = SMTPProvider
        fields = (
            "name",
            "host",
            "port",
            "username",
            "password",
            "use_tls",
            "use_ssl",
            "timeout_seconds",
            "is_active",
        )

    def clean(self):
        cleaned_data = super().clean()

        if cleaned_data.get("use_tls") and cleaned_data.get("use_ssl"):
            raise forms.ValidationError(
                "TLS and SSL cannot both be enabled."
            )

        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        password = self.cleaned_data.get("password")

        if password:
            instance.encrypted_password = encrypt_smtp_password(password)

        if commit:
            instance.save()

        return instance
