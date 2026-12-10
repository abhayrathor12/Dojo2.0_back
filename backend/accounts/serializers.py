from django.contrib.auth import password_validation
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .identity import clean_id, clean_pincode, clean_state
from .models import User

MAX_PHOTO_BYTES = 3 * 1024 * 1024


class UserSerializer(serializers.ModelSerializer):
    """Safe representation of a user (ID number masked)."""

    full_name = serializers.CharField(read_only=True)
    id_number = serializers.CharField(source="masked_id", read_only=True)
    id_type_label = serializers.CharField(source="get_id_type_display", read_only=True)
    photo = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id", "employee_id", "email", "first_name", "last_name", "full_name", "mobile",
            "father_name", "id_type", "id_type_label", "id_number", "address", "state", "pincode",
            "photo", "role", "level",
            "is_active", "date_joined",
        ]
        read_only_fields = fields

    def get_photo(self, obj):
        # Relative URL so it works on any host/IP the app is opened with.
        return obj.photo.url if obj.photo else None


class CreateEmployeeSerializer(serializers.ModelSerializer):
    """Admin or supervisor creates an employee account (public sign-up is closed)."""

    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    confirm_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    photo = serializers.ImageField(required=False, allow_null=True)
    # Declared explicitly so spaces/dashes are normalised before validation.
    id_type = serializers.ChoiceField(choices=User.IdType.choices)
    id_number = serializers.CharField(max_length=20, write_only=True)
    state = serializers.CharField(max_length=60)
    pincode = serializers.CharField(max_length=6)

    class Meta:
        model = User
        fields = [
            "first_name", "last_name", "mobile", "email", "father_name",
            "id_type", "id_number", "address", "state", "pincode", "photo", "password", "confirm_password",
        ]
        extra_kwargs = {
            # Our validate_email gives the friendlier duplicate message.
            "email": {"validators": []},
            "first_name": {"required": True, "allow_blank": False},
            "last_name": {"required": True, "allow_blank": False},
            "mobile": {"required": True, "allow_blank": False},
            "father_name": {"required": True, "allow_blank": False},
            "address": {"required": True, "allow_blank": False},
        }

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value

    def validate_state(self, value):
        value = clean_state(value)
        if not value:
            raise serializers.ValidationError("Please choose your state.")
        return value

    def validate_pincode(self, value):
        value = clean_pincode(value)
        if not value:
            raise serializers.ValidationError("PIN code is required.")
        return value

    def validate_photo(self, value):
        if value and value.size > MAX_PHOTO_BYTES:
            raise serializers.ValidationError("Photo must be smaller than 3 MB.")
        return value

    def validate(self, attrs):
        field, value = clean_id(attrs.pop("id_type"), attrs.pop("id_number"))
        attrs[field] = value
        attrs["id_type"] = User.IdType.PAN if field == "pan" else User.IdType.AADHAAR
        if attrs["password"] != attrs.pop("confirm_password"):
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        candidate = User(
            email=attrs.get("email"),
            first_name=attrs.get("first_name", ""),
            last_name=attrs.get("last_name", ""),
        )
        try:
            password_validation.validate_password(attrs["password"], candidate)
        except Exception as exc:  # django ValidationError
            raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        # Always a new L0 employee, whatever extra fields are sent.
        return User.objects.create_user(
            password=password,
            role=User.Role.EMPLOYEE,
            level=User.Level.L0,
            **validated_data,
        )


class LoginSerializer(TokenObtainPairSerializer):
    """Email + password login that also returns the user profile."""

    default_error_messages = {
        "no_active_account": "Invalid email or password, or the account is deactivated.",
    }

    def validate(self, attrs):
        attrs[self.username_field] = attrs.get(self.username_field, "").strip().lower()
        data = super().validate(attrs)
        data["user"] = UserSerializer(self.user, context=self.context).data
        return data

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["role"] = user.role
        return token


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)

    def validate_current_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate_new_password(self, value):
        password_validation.validate_password(value, self.context["request"].user)
        return value
