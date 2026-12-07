from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["-date_joined"]
    list_display = ["email", "first_name", "last_name", "role", "level", "is_active"]
    list_filter = ["role", "level", "is_active"]
    search_fields = ["email", "first_name", "last_name", "mobile"]
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": ("first_name", "last_name", "mobile", "father_name",
                                "id_type", "aadhaar", "pan", "address", "state", "pincode", "photo")}),
        ("Role & level", {"fields": ("role", "level")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",),
                "fields": ("email", "first_name", "role", "password1", "password2")}),
    )
