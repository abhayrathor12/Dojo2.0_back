from django.contrib.auth import password_validation
from rest_framework import serializers

from .identity import clean_id, clean_pincode, clean_state
from .models import User
from .serializers import MAX_PHOTO_BYTES, UserSerializer


def _validate_password(value, user=None):
    try:
        password_validation.validate_password(value, user)
    except Exception as exc:  # django ValidationError
        raise serializers.ValidationError(list(exc.messages))
    return value


def _unique_email(value, instance=None):
    value = value.strip().lower()
    qs = User.objects.filter(email__iexact=value)
    if instance:
        qs = qs.exclude(pk=instance.pk)
    if qs.exists():
        raise serializers.ValidationError("An account with this email already exists.")
    return value


class SupervisorSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    password = serializers.CharField(write_only=True, required=False)
    photo = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id", "email", "first_name", "last_name", "full_name", "mobile", "photo",
            "is_active", "date_joined", "last_login", "password",
        ]
        read_only_fields = ["id", "is_active", "date_joined", "last_login"]
        extra_kwargs = {
            "first_name": {"required": True, "allow_blank": False},
            "mobile": {"required": False},
        }

    def get_photo(self, obj):
        return UserSerializer(obj, context=self.context).data["photo"]

    def validate_email(self, value):
        return _unique_email(value, self.instance)

    def validate(self, attrs):
        if self.instance is None and not attrs.get("password"):
            raise serializers.ValidationError({"password": "Password is required."})
        if attrs.get("password"):
            candidate = self.instance or User(email=attrs.get("email"), first_name=attrs.get("first_name", ""))
            try:
                _validate_password(attrs["password"], candidate)
            except serializers.ValidationError as exc:
                raise serializers.ValidationError({"password": exc.detail})
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        return User.objects.create_user(password=password, role=User.Role.SUPERVISOR, **validated_data)

    def update(self, instance, validated_data):
        validated_data.pop("password", None)  # password changes go through reset_password
        return super().update(instance, validated_data)


class EmployeeAdminSerializer(UserSerializer):
    """Employee as seen/edited by the admin. Admin sees the full ID number."""

    id_number_full = serializers.CharField(source="id_number", read_only=True)
    aadhaar_full = serializers.CharField(source="aadhaar", read_only=True, default="")
    pan_full = serializers.CharField(source="pan", read_only=True, default="")
    completed_trainings = serializers.SerializerMethodField()

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ["id_number_full", "aadhaar_full", "pan_full", "last_login",
                                               "completed_trainings"]

    def get_completed_trainings(self, obj):
        return obj.progress.filter(status="COMPLETED").count()


class EmployeeUpdateSerializer(serializers.ModelSerializer):
    id_type = serializers.ChoiceField(choices=User.IdType.choices, required=False)
    id_number = serializers.CharField(max_length=20, required=False)
    photo = serializers.ImageField(required=False)

    class Meta:
        model = User
        fields = ["first_name", "last_name", "mobile", "email", "father_name", "id_type", "id_number",
                  "address", "state", "pincode", "photo"]
        extra_kwargs = {
            "first_name": {"allow_blank": False},
            "last_name": {"allow_blank": False},
        }

    def validate_email(self, value):
        return _unique_email(value, self.instance)

    def validate_state(self, value):
        return clean_state(value)

    def validate_pincode(self, value):
        return clean_pincode(value)

    def validate(self, attrs):
        id_type = attrs.pop("id_type", None)
        number = attrs.pop("id_number", None)
        if id_type or number:
            id_type = id_type or self.instance.id_type or User.IdType.AADHAAR
            if not number:
                number = self.instance.id_number
            field, value = clean_id(id_type, number, exclude_pk=self.instance.pk)
            attrs[field] = value
            attrs["id_type"] = id_type
            # switching proof type clears the other number
            attrs["pan" if field == "aadhaar" else "aadhaar"] = None
        return attrs

    def validate_photo(self, value):
        if value.size > MAX_PHOTO_BYTES:
            raise serializers.ValidationError("Photo must be smaller than 3 MB.")
        return value

    def update(self, instance, validated_data):
        new_photo = validated_data.get("photo")
        old_photo = instance.photo if (new_photo and instance.photo) else None
        instance = super().update(instance, validated_data)
        if old_photo:
            old_photo.storage.delete(old_photo.name)
        return instance


class SetActiveSerializer(serializers.Serializer):
    is_active = serializers.BooleanField()


class ResetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True)

    def validate_password(self, value):
        return _validate_password(value, self.context.get("user"))
