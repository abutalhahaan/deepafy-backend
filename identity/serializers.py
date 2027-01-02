from rest_framework import serializers
from django.db import transaction
from .models import (

    AcademicBackground,

    AccountType,

    Hobby,

    JobExperience,

    PersonalAccount,
    PersonalContact,

    PersonalHobby,

    PersonalInterestedCategory,

    PersonalResponsibility,

    ProfessionalAccount,

    UserIdentity,
)

class UserIdentitySerializer(serializers.ModelSerializer):

    class Meta:
        model = UserIdentity

        fields = [
            "user_id",
            "username",
            "email",
            "mobile_number",
            "is_email_verified",
            "is_mobile_verified",
            "status",
            "is_active",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "user_id",
            "is_email_verified",
            "is_mobile_verified",
            "created_at",
            "updated_at",
        ]

class AccountTypeSerializer(serializers.ModelSerializer):
    account_type_display = serializers.CharField(
        source="get_account_type_display",
        read_only=True,
    )

    class Meta:
        model = AccountType
        fields = [
            "id",
            "account_type",
            "account_type_display",
            "is_primary",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
        ]


class PersonalInterestedCategorySerializer(
    serializers.ModelSerializer
):
    category_name = serializers.CharField(
        source="category.name",
        read_only=True,
    )

    class Meta:
        model = PersonalInterestedCategory
        fields = [
            "id",
            "category",
            "category_name",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "category_name",
            "created_at",
            "updated_at",
        ]


class HobbySerializer(serializers.ModelSerializer):
    class Meta:
        model = Hobby
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "is_active",
            "display_order",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
        ]

class PersonalHobbySerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = PersonalHobby

        fields = [
            "id",
            "name",
            "is_active",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
        ]


class PersonalAccountSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source="identity.user_id", read_only=True)
    permanent_country_name = serializers.CharField(
        source="permanent_country.name",
        read_only=True,
    )
    present_country_name = serializers.CharField(
        source="present_country.name",
        read_only=True,
    )

    present_location_name = serializers.CharField(
        source="present_location.name",
        read_only=True,
    )

    class Meta:
        model = PersonalAccount
        fields = [
            "id",
            "identity",
            "user_id",
            "display_name",
            "username",
            "permanent_country",
            "permanent_country_name",
            "permanent_city",
            "permanent_area",
            "permanent_full_address",
            "present_country",
            "present_country_name",
            "present_location",
            "present_location_name",
            "present_city",
            "present_area",
            "present_full_address",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "identity",
            "permanent_country_name",
            "present_country_name",
            "present_location",
            "present_location_name",
            "created_at",
            "updated_at",
        ]


class ProfessionalAccountSerializer(
    serializers.ModelSerializer
):
    class Meta:
        model = ProfessionalAccount
        fields = [
            "id",
            "identity",
            "professional_title",
            "profession",
            "industry",
            "professional_summary",
            "focus_job_area",
            "future_goal",
            "background_color",
            "tab_colors",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "identity",
            "created_at",
            "updated_at",
        ]



class AcademicBackgroundSerializer(
    serializers.ModelSerializer
):
    country_name = serializers.CharField(
        source="country.name",
        read_only=True,
    )

    class Meta:
        model = AcademicBackground

        fields = [
            "id",
            "personal_account",
            "institution_name",
            "institution_type",
            "country",
            "country_name",
            "education_level",
            "degree_certificate",
            "field_of_study",
            "specialization",
            "start_year",
            "end_year",
            "is_currently_studying",
            "result_type",
            "result",
            "description",
            "certificate",
            "visibility",
            "display_order",
            "is_active",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "country_name",
            "created_at",
            "updated_at",
        ]

class JobExperienceSerializer(serializers.ModelSerializer):
    class Meta:
        model = JobExperience

        fields = [
            "id",
            "professional_account",
            "company",
            "company_username",
            "job_title",
            "employment_type",
            "location",
            "start_date",
            "end_date",
            "is_current",
            "description",
            "display_order",
            "is_active",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
        ]


class PersonalResponsibilitySerializer(
    serializers.ModelSerializer
):
    class Meta:
        model = PersonalResponsibility
        fields = [
            "id",
            "personal_account",
            "title",
            "description",
            "display_order",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "personal_account",
            "created_at",
            "updated_at",
        ]        


class SignupSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True,
        min_length=8,
    )

    class Meta:
        model = UserIdentity

        fields = [
            "first_name",
            "last_name",
            "username",
            "email",
            "mobile_number",
            "password",
        ]

        extra_kwargs = {
            "username": {
                "required": False,
                "allow_null": True,
                "allow_blank": True,
            },
            "mobile_number": {
                "required": True,
            },
        }

    def create(self, validated_data):
        password = validated_data.pop("password")

        with transaction.atomic():
            identity = UserIdentity.objects.create(
                **validated_data
            )

            identity.set_password(password)
            identity.save()

            AccountType.objects.create(
                identity=identity,
                account_type=AccountType.Type.PERSONAL,
                is_primary=True,
                is_active=True,
            )

            personal_account = PersonalAccount.objects.create(
                identity=identity,
                display_name=(
                    f"{identity.first_name} "
                    f"{identity.last_name}"
                ).strip(),
                username=identity.username,
            )

            PersonalContact.objects.create(
                personal_account=personal_account,
                contact_type=PersonalContact.ContactType.EMAIL,
                value=identity.email,
                normalized_value=identity.email.lower(),
                is_primary=True,
                is_verified=identity.is_email_verified,
            )

            if identity.mobile_number:
                PersonalContact.objects.create(
                    personal_account=personal_account,
                    contact_type=PersonalContact.ContactType.PHONE,
                    value=identity.mobile_number,
                    normalized_value="".join(identity.mobile_number.split()),
                    is_primary=True,
                    is_verified=identity.is_mobile_verified,
                )

        return identity

class LoginSerializer(serializers.Serializer):
    identifier = serializers.CharField(
        max_length=255,
    )

    password = serializers.CharField(
        write_only=True,
    )      

class ForgotPasswordSerializer(serializers.Serializer):
    identifier = serializers.CharField(max_length=255)


class VerifyOTPSerializer(serializers.Serializer):
    challenge_token = serializers.CharField(max_length=128)
    otp = serializers.CharField(min_length=6, max_length=6)


class VerifyResetLocationSerializer(serializers.Serializer):
    challenge_token = serializers.CharField(max_length=128)
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    accuracy_meters = serializers.FloatField()


class VerifyResetTwoFactorSerializer(serializers.Serializer):
    challenge_token = serializers.CharField(max_length=128)
    method = serializers.ChoiceField(choices=["totp", "recovery_code"])
    code = serializers.CharField(min_length=1, max_length=128)


class ResetPasswordSerializer(serializers.Serializer):
    reset_token = serializers.CharField(max_length=128)
    new_password = serializers.CharField(write_only=True, min_length=8)
    confirm_password = serializers.CharField(write_only=True, min_length=8)

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({
                "confirm_password": "Passwords do not match."
            })
        return attrs


class InstitutionSignupSerializer(serializers.Serializer):
    first_name = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
    )

    last_name = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
    )

    username = serializers.CharField(
        max_length=50,
    )

    email = serializers.EmailField()

    mobile_number = serializers.CharField(
        max_length=30,
    )

    password = serializers.CharField(
        write_only=True,
        min_length=8,
    )

    institution_name = serializers.CharField(
        max_length=255,
    )

    institution_type_ids = serializers.ListField(
        child=serializers.IntegerField(),
        allow_empty=False,
    )

    affiliation_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        allow_empty=True,
    )

    country_id = serializers.IntegerField()

    established_year = serializers.IntegerField(
        required=False,
        allow_null=True,
    )

    management_type = serializers.ChoiceField(
        choices=[
            ("government", "Government"),
            ("non_government", "Non-Government"),
        ],
        required=False,
        allow_blank=True,
    )

    mpo_status = serializers.ChoiceField(
        choices=[
            ("mpo", "MPO"),
            ("non_mpo", "Non-MPO"),
            ("not_applicable", "Not Applicable"),
        ],
        required=False,
        allow_blank=True,
    )

    tagline = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
    )

    description = serializers.CharField(
        required=False,
        allow_blank=True,
    )

    administrative_location_id = serializers.UUIDField(
        required=False,
        allow_null=True,
    )

    full_address = serializers.CharField(
        required=False,
        allow_blank=True,
    )

    website = serializers.URLField(
        required=False,
        allow_blank=True,
    )

    phone = serializers.CharField(
        max_length=30,
        required=False,
        allow_blank=True,
    )

    def validate_username(self, value):
        if UserIdentity.objects.filter(username=value).exists():
            raise serializers.ValidationError(
                "This username is already taken."
            )
        return value

    def validate_mobile_number(self, value):
        if UserIdentity.objects.filter(mobile_number=value).exists():
            raise serializers.ValidationError("This mobile number is already registered.")
        return value

    def validate_email(self, value):
        if UserIdentity.objects.filter(email=value).exists():
            raise serializers.ValidationError(
                "This email is already registered."
            )
        return value

    def validate_institution_type_id(self, value):
        from institution.models import InstitutionType

        if not InstitutionType.objects.filter(
            id=value,
            is_active=True,
        ).exists():
            raise serializers.ValidationError(
                "Invalid institution type."
            )

        return value

    def validate_country_id(self, value):
        from companies.models import Country

        if not Country.objects.filter(
            id=value,
            is_active=True,
        ).exists():
            raise serializers.ValidationError(
                "Invalid country."
            )

        return value
