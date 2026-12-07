"""ID proof (Aadhaar / PAN) and address helpers shared by sign-up and admin edit."""
import re

from rest_framework import serializers

AADHAAR, PAN = "AADHAAR", "PAN"
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
PINCODE_RE = re.compile(r"^[1-9][0-9]{5}$")

INDIAN_STATES = [
    "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh",
    "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep",
    "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry",
    "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand",
    "West Bengal",
]


def clean_id(id_type, number, exclude_pk=None):
    """Validate + normalise an ID number for its type; returns (field_name, value). Raises on error."""
    from .models import User

    raw = (number or "").strip()
    if id_type == AADHAAR:
        value = raw.replace(" ", "").replace("-", "")
        if not value.isdigit() or len(value) != 12:
            raise serializers.ValidationError({"id_number": "Aadhaar number must be exactly 12 digits."})
        field = "aadhaar"
    elif id_type == PAN:
        value = raw.replace(" ", "").upper()
        if not PAN_RE.match(value):
            raise serializers.ValidationError({"id_number": "Enter a valid PAN, e.g. ABCDE1234F."})
        field = "pan"
    else:
        raise serializers.ValidationError({"id_type": "Choose Aadhaar card or PAN card."})
    qs = User.objects.filter(**{field: value})
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        label = "Aadhaar number" if id_type == AADHAAR else "PAN"
        raise serializers.ValidationError({"id_number": f"This {label} is already registered."})
    return field, value


def clean_state(value):
    value = (value or "").strip()
    if value and value not in INDIAN_STATES:
        raise serializers.ValidationError("Choose a state from the list.")
    return value


def clean_pincode(value):
    value = (value or "").strip()
    if value and not PINCODE_RE.match(value):
        raise serializers.ValidationError("PIN code must be 6 digits.")
    return value
