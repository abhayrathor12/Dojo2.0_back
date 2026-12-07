import uuid
from pathlib import Path

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

mobile_validator = RegexValidator(r"^[6-9]\d{9}$", "Enter a valid 10-digit mobile number.")
aadhaar_validator = RegexValidator(r"^\d{12}$", "Aadhaar number must be exactly 12 digits.")


def user_photo_path(instance, filename):
    ext = Path(filename).suffix.lower() or ".jpg"
    return f"user_photos/{uuid.uuid4().hex}{ext}"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("role", User.Role.EMPLOYEE)
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("role", User.Role.ADMIN)
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self._create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        SUPERVISOR = "SUPERVISOR", "Supervisor"
        EMPLOYEE = "EMPLOYEE", "Employee"

    class Level(models.TextChoices):
        L0 = "L0", "L0"
        L1 = "L1", "L1"
        L2 = "L2", "L2"
        L3 = "L3", "L3"
        L4 = "L4", "L4"

    # System-made employee code: EMP001, EMP002, ... (employees only).
    employee_id = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80, blank=True)
    mobile = models.CharField(max_length=10, blank=True, validators=[mobile_validator])
    father_name = models.CharField(max_length=160, blank=True)
    # Only employees must have Aadhaar; null keeps the unique constraint usable for staff.
    aadhaar = models.CharField(
        max_length=12, unique=True, null=True, blank=True, validators=[aadhaar_validator]
    )

    class IdType(models.TextChoices):
        AADHAAR = "AADHAAR", "Aadhaar card"
        PAN = "PAN", "PAN card"

    id_type = models.CharField(max_length=7, choices=IdType.choices, default=IdType.AADHAAR, blank=True)
    pan = models.CharField(max_length=10, unique=True, null=True, blank=True)
    address = models.TextField(blank=True)
    state = models.CharField(max_length=60, blank=True)
    pincode = models.CharField(max_length=6, blank=True)
    photo = models.ImageField(upload_to=user_photo_path, blank=True, null=True)

    role = models.CharField(max_length=12, choices=Role.choices, default=Role.EMPLOYEE)
    level = models.CharField(max_length=2, choices=Level.choices, default=Level.L0)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name"]

    class Meta:
        ordering = ["-date_joined"]

    def __str__(self):
        return f"{self.full_name} <{self.email}>"

    EMP_PREFIX = "EMP"

    @classmethod
    def next_employee_id(cls):
        """Next free code after the highest one used so far (EMP009 -> EMP010)."""
        nums = [int(c[len(cls.EMP_PREFIX):]) for c in cls.objects.filter(employee_id__startswith=cls.EMP_PREFIX)
                .values_list("employee_id", flat=True) if c[len(cls.EMP_PREFIX):].isdigit()]
        return f"{cls.EMP_PREFIX}{max(nums, default=0) + 1:03d}"

    def save(self, *args, **kwargs):
        if self.role == self.Role.EMPLOYEE and not self.employee_id:
            self.employee_id = self.next_employee_id()
        super().save(*args, **kwargs)

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def masked_aadhaar(self):
        if not self.aadhaar:
            return ""
        return f"XXXX-XXXX-{self.aadhaar[-4:]}"

    @property
    def id_number(self):
        """Full ID number of the chosen proof (admin only)."""
        return (self.pan if self.id_type == self.IdType.PAN else self.aadhaar) or ""

    @property
    def masked_id(self):
        if self.id_type == self.IdType.PAN:
            return f"XXXXXX{self.pan[-4:]}" if self.pan else ""
        return self.masked_aadhaar

    @property
    def level_number(self):
        return int(self.level[1])
