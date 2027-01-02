from core.services.protected_storage import ProtectedMediaStorage
import uuid

from django.contrib.auth.models import AbstractBaseUser
from django.db import models
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType


class UserIdentityManager(
    models.Manager
):

    def get_by_natural_key(
        self,
        username,
    ):

        return self.get(
            email=username
        )


class UserIdentity(AbstractBaseUser):

    objects = UserIdentityManager()


    class Status(models.TextChoices):

        DRAFT = "draft", "Draft"
        PENDING_VERIFICATION = "pending_verification", "Pending Verification"
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
        SUSPENDED = "suspended", "Suspended"
        RESTRICTED = "restricted", "Restricted"
        LOCKED = "locked", "Locked"
        DEACTIVATED = "deactivated", "Deactivated"
        DELETED = "deleted", "Deleted"

    user_id = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
    )

    password = models.CharField(
        max_length=128,
        default="!",
    ) 

    first_name = models.CharField(
        max_length=100,
        blank=True,
        default="",
    )

    last_name = models.CharField(
        max_length=100,
        blank=True,
        default="",
    )

    username = models.CharField(
        max_length=50,
        unique=True,
        null=True,
        blank=True,
    )

    email = models.EmailField(
        unique=True,
    )

    mobile_number = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True,
    )

    is_email_verified = models.BooleanField(
        default=False,
    )

    is_mobile_verified = models.BooleanField(
        default=False,
    )

    status = models.CharField(
        max_length=30,
        choices=Status.choices,
        default=Status.DRAFT,
    )

    is_active = models.BooleanField(
        default=True,
    )

    is_staff = models.BooleanField(
        default=False,
    )

    is_superuser = models.BooleanField(
        default=False,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    USERNAME_FIELD = "email"

    REQUIRED_FIELDS = []

    def has_perm(
        self,
        perm,
        obj=None,
    ):

        return self.is_superuser


    def has_module_perms(
        self,
        app_label,
    ):

        return self.is_superuser

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.username or self.email or str(self.user_id)


class AccountType(models.Model):
    class Type(models.TextChoices):
        PERSONAL = "personal", "Personal Account"
        PROFESSIONAL = "professional", "Professional Account"
        COMPANY = "company", "Company Account"
        INSTITUTION = "institution", "Institution Account"

    identity = models.ForeignKey(
        UserIdentity,
        on_delete=models.CASCADE,
        related_name="account_types",
    )
    account_type = models.CharField(
        max_length=30,
        choices=Type.choices,
    )
    is_primary = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["identity", "account_type"],
                name="unique_account_type_per_identity",
            )
        ]
        ordering = ["account_type"]

    def __str__(self):
        return (
            f"{self.identity.user_id} - "
            f"{self.get_account_type_display()}"
        )


class Language(models.Model):
    name = models.CharField(
        max_length=100,
        unique=True,
    )

    code = models.CharField(
        max_length=20,
        unique=True,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

class PersonalLanguage(models.Model):
    class Proficiency(models.TextChoices):
        BASIC = "basic", "Basic"
        CONVERSATIONAL = "conversational", "Conversational"
        FLUENT = "fluent", "Fluent"
        NATIVE = "native", "Native"

    personal_account = models.ForeignKey(
        "PersonalAccount",
        on_delete=models.CASCADE,
        related_name="languages",
    )

    language = models.ForeignKey(
        Language,
        on_delete=models.PROTECT,
        related_name="personal_languages",
    )

    proficiency = models.CharField(
        max_length=30,
        choices=Proficiency.choices,
        default=Proficiency.CONVERSATIONAL,
    )

    speaking_proficiency = models.CharField(
        max_length=30,
        choices=Proficiency.choices,
        default=Proficiency.CONVERSATIONAL,
    )

    listening_proficiency = models.CharField(
        max_length=30,
        choices=Proficiency.choices,
        default=Proficiency.CONVERSATIONAL,
    )

    reading_proficiency = models.CharField(
        max_length=30,
        choices=Proficiency.choices,
        default=Proficiency.CONVERSATIONAL,
    )

    writing_proficiency = models.CharField(
        max_length=30,
        choices=Proficiency.choices,
        default=Proficiency.CONVERSATIONAL,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["personal_account", "language"],
                name="unique_personal_language",
            )
        ]
        ordering = ["language__name"]

    def __str__(self):
        return (
            f"{self.personal_account.identity.user_id} - "
            f"{self.language.name}"
        )

class PersonalAccount(models.Model):
    identity = models.OneToOneField(
        UserIdentity,
        on_delete=models.CASCADE,
        related_name="personal_account",
    )

    display_name = models.CharField(
        max_length=255,
        blank=True,
    )

    username = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True,
    )

    bio = models.TextField(
        blank=True,
    )

    mother_tongue = models.ForeignKey(
        Language,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mother_tongue_users",
    )

    permanent_country = models.ForeignKey(
        "organization.Country",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="personal_permanent_addresses",
    )

    permanent_city = models.CharField(
        max_length=255,
        blank=True,
    )

    permanent_area = models.CharField(
        max_length=255,
        blank=True,
    )

    permanent_full_address = models.TextField(
        blank=True,
    )

    present_country = models.ForeignKey(
        "organization.Country",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="personal_present_addresses",
    )

    present_location = models.ForeignKey(
        "organization.AdministrativeLocation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="personal_present_locations",
    )

    present_city = models.CharField(
        max_length=255,
        blank=True,
    )

    present_area = models.CharField(
        max_length=255,
        blank=True,
    )

    present_full_address = models.TextField(
        blank=True,
    )

    profile_photo = models.ImageField(
        upload_to="profile_photos/",
        null=True,
        blank=True,
    )

    cover_photo = models.ImageField(
        upload_to="cover_photos/",
        null=True,
        blank=True,
    )

    date_of_birth = models.DateField(
        null=True,
        blank=True,
    )

    class Gender(models.TextChoices):
        MALE = "male", "Male"
        FEMALE = "female", "Female"
        OTHER = "other", "Other"
        PREFER_NOT_TO_SAY = (
            "prefer_not_to_say",
            "Prefer not to say",
        )

    gender = models.CharField(
        max_length=30,
        choices=Gender.choices,
        blank=True,
    )

    nationality = models.ForeignKey(
        "organization.Country",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="personal_nationalities",
    )

    background_color = models.CharField(
        max_length=20,
        default="#FFFFFF",
    )

    background_image = models.ImageField(
        upload_to="personal_backgrounds/",
        null=True,
        blank=True,
    )

    tab_colors = models.JSONField(
        default=dict,
        blank=True,
    )

    appearance_settings = models.JSONField(
        default=dict,
        blank=True,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    def __str__(self):
        return (
            self.display_name
            or self.username
            or f"Personal Account - {self.identity.user_id}"
        )


class PersonalContact(models.Model):
    class ContactType(models.TextChoices):
        EMAIL = "email", "Email"
        PHONE = "phone", "Phone"

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="contacts",
    )

    contact_type = models.CharField(
        max_length=10,
        choices=ContactType.choices,
    )

    value = models.CharField(max_length=255)

    normalized_value = models.CharField(max_length=255)

    is_primary = models.BooleanField(default=False)

    is_verified = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["contact_type", "normalized_value"],
                name="unique_personal_contact_value",
            ),
            models.UniqueConstraint(
                fields=["personal_account", "contact_type"],
                condition=models.Q(is_primary=True),
                name="unique_primary_contact_per_type",
            ),
        ]

    def __str__(self):
        return f"{self.contact_type}: {self.value}"

class PersonalInterestedCategory(models.Model):
    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="interested_categories",
    )

    category = models.ForeignKey(
        "category_engine.Category",
        on_delete=models.PROTECT,
        related_name="personal_interested_categories",
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["personal_account", "category"],
                name="unique_personal_interested_category",
            )
        ]
        ordering = ["category__name"]

    def __str__(self):
        return (
            f"{self.personal_account.identity.user_id} - "
            f"{self.category.name}"
        )


class Hobby(models.Model):
    name = models.CharField(
        max_length=100,
    )

    slug = models.SlugField(
        max_length=120,
        unique=True,
    )

    description = models.TextField(
        blank=True,
    )

    is_active = models.BooleanField(
        default=True,
    )

    display_order = models.PositiveIntegerField(
        default=0,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["display_order", "name"]

    def __str__(self):
        return self.name


class PersonalHobby(models.Model):

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="hobbies",
    )

    name = models.CharField(
        max_length=100,
        null=True,
        blank=True,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )


    class Meta:

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "personal_account",
                    "name",
                ],
                name="unique_personal_hobby_name",
            )
        ]

        ordering = [
            "created_at",
        ]


    def __str__(self):

        return (
            f"{self.personal_account.identity.user_id} - "
            f"{self.name}"
        )

class ProfessionalAccount(models.Model):
    identity = models.OneToOneField(
        UserIdentity,
        on_delete=models.CASCADE,
        related_name="professional_account",
    )

    professional_title = models.CharField(
        max_length=255,
        blank=True,
    )

    profession = models.CharField(
        max_length=255,
        blank=True,
    )

    industry = models.CharField(
        max_length=255,
        blank=True,
    )

    professional_summary = models.TextField(
        blank=True,
    )

    focus_job_area = models.TextField(
        blank=True,
    )

    future_goal = models.TextField(
        blank=True,
    )

    background_color = models.CharField(
        max_length=20,
        default="#FFFFFF",
    )

    background_image = models.ImageField(
        upload_to="professional_backgrounds/",
        null=True,
        blank=True,
    )

    tab_colors = models.JSONField(
        default=dict,
        blank=True,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    def __str__(self):
        return f"Professional Account - {self.identity.user_id}"


class AcademicBackground(models.Model):
    class Visibility(models.TextChoices):
        PUBLIC = "public", "Public"
        CONNECTIONS = "connections", "Connections"
        PRIVATE = "private", "Private"

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="academic_backgrounds",
        null=True,
        blank=True,
    )

    institution_name = models.CharField(
        max_length=255,
    )

    institution_type = models.CharField(
        max_length=100,
    )

    country = models.ForeignKey(
        "organization.Country",
        on_delete=models.PROTECT,
        related_name="personal_academic_backgrounds",
    )

    education_level = models.CharField(
        max_length=100,
    )

    degree_certificate = models.CharField(
        max_length=255,
    )

    field_of_study = models.CharField(
        max_length=255,
        blank=True,
    )

    specialization = models.CharField(
        max_length=255,
        blank=True,
    )

    start_year = models.PositiveIntegerField()

    end_year = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    is_currently_studying = models.BooleanField(
        default=False,
    )

    result_type = models.CharField(
        max_length=100,
        blank=True,
    )

    result = models.CharField(
        max_length=100,
        blank=True,
    )

    description = models.TextField(
        blank=True,
    )

    certificate = models.FileField(
        upload_to="academic_certificates/",
        null=True,
        blank=True,
    )

    visibility = models.CharField(
        max_length=20,
        choices=Visibility.choices,
        default=Visibility.PUBLIC,
    )

    display_order = models.PositiveIntegerField(
        default=0,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = [
            "display_order",
            "-start_year",
            "institution_name",
        ]

    def __str__(self):
        return (
            f"{self.degree_certificate} - "
            f"{self.institution_name}"
        )


class JobExperience(models.Model):

    professional_account = models.ForeignKey(
        ProfessionalAccount,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="job_experiences",
    )

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="job_experiences",
    )

    company = models.CharField(
        max_length=255,
    )

    company_username = models.CharField(
        max_length=150,
        blank=True,
        default="",
    )

    job_title = models.CharField(
        max_length=255,
    )

    employment_type = models.CharField(
        max_length=100,
        blank=True,
    )

    location = models.CharField(
        max_length=255,
        blank=True,
    )

    start_date = models.DateField(
        null=True,
        blank=True,
    )

    end_date = models.DateField(
        null=True,
        blank=True,
    )

    is_current = models.BooleanField(
        default=False,
    )

    description = models.TextField(
        blank=True,
    )

    display_order = models.PositiveIntegerField(
        default=0,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    def __str__(self):
        return f"{self.job_title} - {self.company}"


class PersonalRunningProfession(models.Model):
    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="running_professions",
    )

    job_experience = models.ForeignKey(
        JobExperience,
        on_delete=models.CASCADE,
        related_name="selected_running_professions",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["personal_account", "job_experience"],
                name="unique_personal_running_profession",
            )
        ]

    def __str__(self):
        return f"{self.personal_account.identity.user_id} - {self.job_experience.job_title}"


class PersonalHighestAcademicBackground(models.Model):
    personal_account = models.OneToOneField(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="highest_academic_selection",
    )

    academic_background = models.ForeignKey(
        AcademicBackground,
        on_delete=models.CASCADE,
        related_name="selected_as_highest",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.personal_account.identity.user_id} - {self.academic_background.degree_certificate}"


class Skill(models.Model):
    name = models.CharField(
        max_length=200,
        unique=True,
    )

    slug = models.SlugField(
        unique=True,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                models.functions.Lower(
                    models.functions.Trim("name")
                ),
                name="unique_normalized_skill_name",
            )
        ]

    def __str__(self):
        return self.name





class FreeTimeActivity(models.Model):

    name = models.CharField(
        max_length=200,
        unique=True,
    )

    slug = models.SlugField(unique=True)

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                models.functions.Lower(
                    models.functions.Trim("name")
                ),
                name="unique_normalized_free_time_activity",
            )
        ]

    def __str__(self):
        return self.name


class PersonalFreeTimeActivity(models.Model):

    FREQUENCY_CHOICES = [
        ("daily", "Daily"),
        ("frequently", "Frequently"),
        ("occasionally", "Occasionally"),
        ("rarely", "Rarely"),
    ]

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="free_time_activities",
    )

    activity = models.ForeignKey(
        FreeTimeActivity,
        on_delete=models.PROTECT,
        related_name="personal_accounts",
    )

    frequency = models.CharField(
        max_length=20,
        choices=FREQUENCY_CHOICES,
        blank=True,
        default="",
    )

    description = models.TextField(
        blank=True,
        default="",
    )

    display_order = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["personal_account", "activity"],
                name="unique_personal_free_time_activity",
            )
        ]

    def __str__(self):
        return f"{self.personal_account_id} - {self.activity.name}"


class PersonalAccountSkill(models.Model):

    LEVEL_CHOICES = [
        ("beginner", "Beginner"),
        ("intermediate", "Intermediate"),
        ("advanced", "Advanced"),
        ("expert", "Expert"),
    ]

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="personal_skills",
    )

    skill = models.ForeignKey(
        Skill,
        on_delete=models.PROTECT,
        related_name="personal_accounts",
    )

    level = models.CharField(
        max_length=20,
        choices=LEVEL_CHOICES,
        default="beginner",
    )

    experience_years = models.PositiveIntegerField(default=0)

    description = models.TextField(blank=True, default="")

    display_order = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["personal_account", "skill"],
                name="unique_personal_account_skill",
            )
        ]

    def __str__(self):
        return f"{self.personal_account_id} - {self.skill.name}"


class PersonalResponsibility(models.Model):
    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="responsibilities",
    )

    title = models.CharField(
        max_length=255,
    )

    description = models.TextField(
        blank=True,
        default="",
    )

    display_order = models.PositiveIntegerField(
        default=0,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["display_order", "id"]

    def __str__(self):
        return self.title    



class PersonalAchievement(models.Model):

    PRIVACY_CHOICES = [
        ("public", "Public"),
        ("connections", "Connections Only"),
        ("private", "Only Me"),
    ]

    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="achievements",
    )

    title = models.CharField(max_length=255)

    category = models.CharField(
        max_length=100,
        blank=True,
        default="",
    )

    issuing_organization = models.CharField(
        max_length=255,
        blank=True,
        default="",
    )

    achievement_date = models.DateField(
        null=True,
        blank=True,
    )

    description = models.TextField(
        blank=True,
        default="",
    )

    certificate = models.ImageField(
        storage=ProtectedMediaStorage(),
        upload_to="personal/achievements/",
        null=True,
        blank=True,
    )

    privacy = models.CharField(
        max_length=20,
        choices=PRIVACY_CHOICES,
        default="private",
    )

    display_order = models.PositiveIntegerField(default=0)

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "-achievement_date", "-id"]

    def __str__(self):
        return self.title


class PersonalFutureGoal(models.Model):
    personal_account = models.ForeignKey(
        PersonalAccount,
        on_delete=models.CASCADE,
        related_name="future_goals",
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default="")
    target_date = models.DateField(null=True, blank=True)
    display_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "id"]

    def __str__(self):
        return self.title


class PasswordResetOTP(models.Model):
    identity = models.ForeignKey(
        UserIdentity,
        on_delete=models.CASCADE,
        related_name="password_reset_otps",
    )

    otp = models.CharField(
        max_length=6,
    )

    otp_hash = models.CharField(max_length=128, blank=True, default="")

    challenge_token_hash = models.CharField(max_length=64, blank=True, default="")

    challenge_token_expires_at = models.DateTimeField(null=True, blank=True)

    challenge_stage = models.CharField(max_length=20, blank=True, default="")

    trusted_location_required = models.BooleanField(default=False)

    two_factor_required = models.BooleanField(default=False)
    trusted_location_verified = models.BooleanField(default=False)
    two_factor_verified = models.BooleanField(default=False)

    failed_attempts = models.PositiveSmallIntegerField(default=0)

    locked_until = models.DateTimeField(null=True, blank=True)

    reset_token_hash = models.CharField(max_length=128, blank=True, default="")

    reset_token_expires_at = models.DateTimeField(null=True, blank=True)

    reset_token_used_at = models.DateTimeField(null=True, blank=True)

    expires_at = models.DateTimeField()

    is_used = models.BooleanField(
        default=False,
    )

    is_verified = models.BooleanField(
        default=False,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return (
            f"Password Reset OTP - "
            f"{self.identity.user_id}"
        )        
class SocialMediaPlatform(models.Model):
    name = models.CharField(
        max_length=100,
        unique=True,
    )

    slug = models.SlugField(
        max_length=120,
        unique=True,
    )

    icon = models.ImageField(
        upload_to="social_media_platforms/",
        null=True,
        blank=True,
    )

    url_template = models.CharField(
        max_length=500,
        help_text="Use {username} as the username placeholder.",
    )

    is_active = models.BooleanField(
        default=True,
    )

    display_order = models.PositiveIntegerField(
        default=0,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["display_order", "name"]

    def save(self, *args, **kwargs):
        old_template = None

        if self.pk:
            old_template = (
                type(self)
                .objects
                .filter(pk=self.pk)
                .values_list("url_template", flat=True)
                .first()
            )

        super().save(*args, **kwargs)

        if old_template is not None and old_template != self.url_template:
            social_media_items = UserSocialMedia.objects.filter(
                platform=self
            )

            for social_media in social_media_items:
                social_media.url = self.url_template.replace(
                    "{username}",
                    social_media.username.strip(),
                )
                type(social_media).objects.filter(
                    pk=social_media.pk
                ).update(
                    url=social_media.url,
                    updated_at=social_media.updated_at,
                )

    def __str__(self):
        return self.name


class UserSocialMedia(models.Model):
    identity = models.ForeignKey(
        UserIdentity,
        on_delete=models.CASCADE,
        related_name="social_media",
    )

    platform = models.ForeignKey(
        SocialMediaPlatform,
        on_delete=models.PROTECT,
        related_name="user_social_media",
    )

    username = models.CharField(
        max_length=255,
    )

    url = models.CharField(
        max_length=1000,
        editable=False,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["identity", "platform"],
                name="unique_user_social_media_platform",
            )
        ]
        ordering = ["platform__display_order", "platform__name"]

    def save(self, *args, **kwargs):
        self.url = self.platform.url_template.replace(
            "{username}",
            self.username.strip(),
        )
        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.identity.user_id} - "
            f"{self.platform.name}"
        )


class Connection(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        BLOCKED = "blocked", "Blocked"

    sender = models.ForeignKey(
        UserIdentity, on_delete=models.CASCADE,
        related_name="sent_connections",
    )
    receiver = models.ForeignKey(
        UserIdentity, on_delete=models.CASCADE,
        related_name="received_connections",
    )

    sender_account_content_type = models.ForeignKey(
        ContentType, on_delete=models.PROTECT,
        null=True, blank=True, related_name="+",
    )
    sender_account_object_id = models.CharField(
        max_length=64, null=True, blank=True,
    )
    sender_account = GenericForeignKey(
        "sender_account_content_type",
        "sender_account_object_id",
        for_concrete_model=False,
    )

    receiver_account_content_type = models.ForeignKey(
        ContentType, on_delete=models.PROTECT,
        null=True, blank=True, related_name="+",
    )
    receiver_account_object_id = models.CharField(
        max_length=64, null=True, blank=True,
    )
    receiver_account = GenericForeignKey(
        "receiver_account_content_type",
        "receiver_account_object_id",
        for_concrete_model=False,
    )

    status = models.CharField(
        max_length=20, choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["sender", "receiver"],
                condition=models.Q(
                    sender_account_content_type__isnull=True,
                    receiver_account_content_type__isnull=True,
                ),
                name="uniq_conn_legacy_pair",
            ),
            models.UniqueConstraint(
                fields=[
                    "sender_account_content_type",
                    "sender_account_object_id",
                    "receiver_account_content_type",
                    "receiver_account_object_id",
                ],
                condition=models.Q(
                    sender_account_content_type__isnull=False,
                    sender_account_object_id__isnull=False,
                    receiver_account_content_type__isnull=False,
                    receiver_account_object_id__isnull=False,
                ),
                name="uniq_conn_account_pair",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        sender_account_content_type__isnull=True,
                        sender_account_object_id__isnull=True,
                        receiver_account_content_type__isnull=True,
                        receiver_account_object_id__isnull=True,
                    )
                    | models.Q(
                        sender_account_content_type__isnull=False,
                        sender_account_object_id__isnull=False,
                        receiver_account_content_type__isnull=False,
                        receiver_account_object_id__isnull=False,
                    )
                ),
                name="conn_account_refs_complete",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(sender_account_content_type__isnull=True)
                    | ~models.Q(
                        sender_account_content_type=models.F(
                            "receiver_account_content_type"
                        ),
                        sender_account_object_id=models.F(
                            "receiver_account_object_id"
                        ),
                    )
                ),
                name="prevent_conn_account_self",
            ),
        ]
        indexes = [
            models.Index(
                fields=[
                    "sender_account_content_type",
                    "sender_account_object_id",
                ],
                name="conn_sender_account_idx",
            ),
            models.Index(
                fields=[
                    "receiver_account_content_type",
                    "receiver_account_object_id",
                ],
                name="conn_receiver_account_idx",
            ),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.sender.user_id} -> {self.receiver.user_id} ({self.status})"

class Colleague(models.Model):
    class RequestStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        PREVIOUS = "previous", "Previous"

    sender = models.ForeignKey(
        UserIdentity,
        on_delete=models.CASCADE,
        related_name="sent_colleague_requests",
    )

    receiver = models.ForeignKey(
        UserIdentity,
        on_delete=models.CASCADE,
        related_name="received_colleague_requests",
    )

    request_status = models.CharField(
        max_length=20,
        choices=RequestStatus.choices,
        default=RequestStatus.PENDING,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.RUNNING,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["sender", "receiver"],
                name="unique_colleague_request_direction",
            )
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return (
            f"{self.sender.user_id} -> "
            f"{self.receiver.user_id} "
            f"({self.request_status}, {self.status})"
        )

class Follow(models.Model):
    follower = models.ForeignKey(
        UserIdentity, on_delete=models.CASCADE,
        related_name="following",
    )
    following = models.ForeignKey(
        UserIdentity, on_delete=models.CASCADE,
        related_name="followers",
    )

    follower_account_content_type = models.ForeignKey(
        ContentType, on_delete=models.PROTECT,
        null=True, blank=True, related_name="+",
    )
    follower_account_object_id = models.CharField(
        max_length=64, null=True, blank=True,
    )
    follower_account = GenericForeignKey(
        "follower_account_content_type",
        "follower_account_object_id",
        for_concrete_model=False,
    )

    following_account_content_type = models.ForeignKey(
        ContentType, on_delete=models.PROTECT,
        null=True, blank=True, related_name="+",
    )
    following_account_object_id = models.CharField(
        max_length=64, null=True, blank=True,
    )
    following_account = GenericForeignKey(
        "following_account_content_type",
        "following_account_object_id",
        for_concrete_model=False,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["follower", "following"],
                condition=models.Q(
                    follower_account_content_type__isnull=True,
                    following_account_content_type__isnull=True,
                ),
                name="uniq_follow_legacy_pair",
            ),
            models.UniqueConstraint(
                fields=[
                    "follower_account_content_type",
                    "follower_account_object_id",
                    "following_account_content_type",
                    "following_account_object_id",
                ],
                condition=models.Q(
                    follower_account_content_type__isnull=False,
                    follower_account_object_id__isnull=False,
                    following_account_content_type__isnull=False,
                    following_account_object_id__isnull=False,
                ),
                name="uniq_follow_account_pair",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        follower_account_content_type__isnull=True,
                        follower_account_object_id__isnull=True,
                        following_account_content_type__isnull=True,
                        following_account_object_id__isnull=True,
                    )
                    | models.Q(
                        follower_account_content_type__isnull=False,
                        follower_account_object_id__isnull=False,
                        following_account_content_type__isnull=False,
                        following_account_object_id__isnull=False,
                    )
                ),
                name="follow_account_refs_complete",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(follower_account_content_type__isnull=True)
                    | ~models.Q(
                        follower_account_content_type=models.F(
                            "following_account_content_type"
                        ),
                        follower_account_object_id=models.F(
                            "following_account_object_id"
                        ),
                    )
                ),
                name="prevent_follow_account_self",
            ),
            models.CheckConstraint(
                condition=~models.Q(
                    follower=models.F("following"),
                    follower_account_content_type__isnull=True,
                    following_account_content_type__isnull=True,
                ),
                name="prevent_legacy_follow_self",
            ),
        ]
        indexes = [
            models.Index(
                fields=[
                    "follower_account_content_type",
                    "follower_account_object_id",
                ],
                name="follow_follower_account_idx",
            ),
            models.Index(
                fields=[
                    "following_account_content_type",
                    "following_account_object_id",
                ],
                name="follow_following_account_idx",
            ),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.follower.user_id} -> {self.following.user_id}"

