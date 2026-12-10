from datetime import timedelta

from django.conf import settings

from django.db.models import Count, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from training.exports import SUPERVISOR_COLS, employee_export, table_export
from training.models import ModuleProgress, TestAttempt, TrainingModule

from .admin_serializers import (
    EmployeeAdminSerializer,
    EmployeeUpdateSerializer,
    ResetPasswordSerializer,
    SetActiveSerializer,
    SupervisorSerializer,
)
from .models import User
from .permissions import IsAdmin
from .serializers import LoginSerializer, UserSerializer


DOJO = "ADVANCE_DOJO"  # "level" filter value: employees who completed Advance Dojo


def dojo_completed_ids(qs):
    return qs.filter(progress__module__code=DOJO, progress__status=ModuleProgress.Status.COMPLETED).values("id")


def filter_level(qs, level):
    """level=L0..L4 (current level) or ADVANCE_DOJO (completed the Advance Dojo training)."""
    if level in User.Level.values:
        return qs.filter(level=level)
    if level == DOJO:
        return qs.filter(id__in=dojo_completed_ids(qs))
    return qs


def level_count_map(qs):
    rows = dict(qs.values_list("level").annotate(n=Count("id")))
    counts = {lvl: rows.get(lvl, 0) for lvl in User.Level.values}
    return {"all": sum(counts.values()), **counts, DOJO: qs.filter(id__in=dojo_completed_ids(qs)).count()}


def dojo_summary(employees):
    """Advance Dojo figures for the dashboards."""
    done = employees.filter(id__in=dojo_completed_ids(employees))
    return {
        "completed": done.count(),
        "in_training": employees.filter(progress__module__code=DOJO).exclude(id__in=done.values("id")).distinct().count(),
        "eligible": employees.filter(level=User.Level.L4).count(),
    }


class StandardPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


def apply_user_filters(qs, params):
    search = params.get("search", "").strip()
    if search:
        qs = qs.filter(
            Q(first_name__icontains=search) | Q(last_name__icontains=search)
            | Q(email__icontains=search) | Q(mobile__icontains=search) | Q(employee_id__icontains=search)
        )
    status_ = params.get("status")
    if status_ == "active":
        qs = qs.filter(is_active=True)
    elif status_ == "inactive":
        qs = qs.filter(is_active=False)
    return qs


class AccountActionsMixin:
    """activate/deactivate and reset password for a managed account."""

    @action(detail=True, methods=["post"], url_path="set-active")
    def set_active(self, request, pk=None):
        user = self.get_object()
        ser = SetActiveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user.is_active = ser.validated_data["is_active"]
        user.save(update_fields=["is_active"])
        return Response(self.get_serializer(user).data)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        user = self.get_object()
        ser = ResetPasswordSerializer(data=request.data, context={"user": user})
        ser.is_valid(raise_exception=True)
        user.set_password(ser.validated_data["password"])
        user.save(update_fields=["password"])
        return Response({"detail": f"Password reset for {user.full_name}."})


EXPORT_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
LEVEL_TITLES = {"L0": "Trainee", "L1": "Operator", "L2": "Skilled", "L3": "Advanced", "L4": "Expert"}


def file_response(body, kind, name):
    resp = HttpResponse(body, content_type=EXPORT_TYPES[kind])
    resp["Content-Disposition"] = f'attachment; filename="{name}-{timezone.localtime():%Y%m%d-%H%M}.{kind}"'
    return resp


def describe_employee_filters(params):
    level = params.get("level")
    parts = [f"{level} - {LEVEL_TITLES[level]} employees" if level in LEVEL_TITLES
             else "Advance Dojo completed" if level == DOJO else "All levels"]
    if params.get("status") in ("active", "inactive"):
        parts.append(params["status"].capitalize())
    if params.get("search", "").strip():
        parts.append(f"Search: {params['search'].strip()}")
    return " / ".join(parts)


def employee_export_response(qs, params, kind):
    """Excel/PDF of an employee list (ID numbers masked). Used by the admin and supervisor pages."""
    done = Count("progress", filter=Q(progress__status=ModuleProgress.Status.COMPLETED))
    rows = [{
        "employee_id": u.employee_id or "", "name": u.full_name, "email": u.email, "mobile": u.mobile,
        "level": f"{u.level} - {LEVEL_TITLES.get(u.level, '')}",
        "status": "Active" if u.is_active else "Inactive", "completed": u.completed,
        "father_name": u.father_name, "id_type": u.get_id_type_display(), "id_number": u.masked_id,
        "address": u.address, "state": u.state, "pincode": u.pincode,
        "joined": u.date_joined, "last_login": u.last_login or "Never",
    } for u in qs.annotate(completed=done)]
    body = employee_export(kind, rows, describe_employee_filters(params))
    level = params.get("level")
    scope = level.lower().replace("_", "-") if level in (*User.Level.values, DOJO) else "all"
    return file_response(body, kind, f"employees-{scope}")


class SupervisorViewSet(AccountActionsMixin, mixins.ListModelMixin, mixins.CreateModelMixin,
                        mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAdmin]
    serializer_class = SupervisorSerializer

    def get_queryset(self):
        qs = User.objects.filter(role=User.Role.SUPERVISOR).order_by("first_name", "last_name")
        return apply_user_filters(qs, self.request.query_params)

    @action(detail=False, methods=["get"], url_path=r"export/(?P<kind>xlsx|pdf)")
    def export(self, request, kind=None):
        """Supervisor accounts with the page's search / status filters."""
        qs = self.get_queryset().annotate(n_reviews=Count("reviews", distinct=True))
        rows = [{
            "name": u.full_name, "email": u.email, "mobile": u.mobile,
            "status": "Active" if u.is_active else "Inactive", "reviews": u.n_reviews,
            "joined": u.date_joined, "last_login": u.last_login or "Never",
        } for u in qs]
        params = request.query_params
        parts = [{"active": "Active", "inactive": "Inactive"}.get(params.get("status"), "All supervisors")]
        if params.get("search", "").strip():
            parts.append(f"Search: {params['search'].strip()}")
        body = table_export(kind, "Supervisors", SUPERVISOR_COLS, rows, " / ".join(parts), "supervisors")
        return file_response(body, kind, "supervisors")


class EmployeeViewSet(AccountActionsMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                      mixins.UpdateModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAdmin]
    pagination_class = StandardPagination
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    ORDERING = {
        "newest": "-date_joined", "oldest": "date_joined", "name": "first_name",
        "level": "-level", "level_asc": "level",
    }

    def get_serializer_class(self):
        if self.action in ("update", "partial_update"):
            return EmployeeUpdateSerializer
        return EmployeeAdminSerializer if self.action == "retrieve" else UserSerializer

    def get_queryset(self):
        params = self.request.query_params
        qs = User.objects.filter(role=User.Role.EMPLOYEE)
        qs = filter_level(qs, params.get("level"))
        qs = apply_user_filters(qs, params)
        order = self.ORDERING.get(params.get("ordering"), "-date_joined")
        return qs.order_by(order, "first_name")

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = EmployeeUpdateSerializer(instance, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(EmployeeAdminSerializer(instance, context={"request": request}).data)

    @action(detail=False, methods=["get"], url_path=r"export/(?P<kind>xlsx|pdf)")
    def export(self, request, kind=None):
        """Download the employee list with the same level / status / search / sort filters as the page."""
        return employee_export_response(self.get_queryset(), request.query_params, kind)

    @action(detail=False, methods=["get"], url_path="level-counts")
    def level_counts(self, request):
        params = request.query_params.copy()
        qs = apply_user_filters(User.objects.filter(role=User.Role.EMPLOYEE), params)
        return Response(level_count_map(qs))


class AdminStatsView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        employees = User.objects.filter(role=User.Role.EMPLOYEE)
        week_ago = timezone.now() - timedelta(days=7)
        levels = dict(employees.values_list("level").annotate(n=Count("id")))
        outcomes = dict(TestAttempt.objects.values_list("review_status").annotate(n=Count("id")))
        # A training counts as completed by an employee who finished it, or (for level
        # trainings) who is already at or above the level it awards.
        module_rows = []
        for m in TrainingModule.objects.filter(is_active=True):
            done = Q(progress__module=m, progress__status=ModuleProgress.Status.COMPLETED)
            if m.awards_level:
                done |= Q(level__gte=m.awards_level)
            module_rows.append({"id": m.id, "code": m.code, "title": m.title,
                                "completed": employees.filter(done).distinct().count()})
        recent = employees.order_by("-date_joined")[:6]
        return Response({
            "employees": {
                "total": employees.count(),
                "active": employees.filter(is_active=True).count(),
                "new_this_week": employees.filter(date_joined__gte=week_ago).count(),
                "by_level": {lvl: levels.get(lvl, 0) for lvl in User.Level.values},
                "advance_dojo": dojo_summary(employees),
            },
            "supervisors": {
                "total": User.objects.filter(role=User.Role.SUPERVISOR).count(),
                "active": User.objects.filter(role=User.Role.SUPERVISOR, is_active=True).count(),
            },
            "pending_reviews": outcomes.get(TestAttempt.Review.PENDING, 0),
            "review_outcomes": {k: outcomes.get(k, 0) for k in TestAttempt.Review.values},
            "completions": module_rows,
            "recent_employees": UserSerializer(recent, many=True, context={"request": request}).data,
        })


class OpenAsEmployeeView(APIView):
    """Admin's "Open as > Employee": sign in as the employee named in OPEN_AS_EMPLOYEE_EMAIL.

    No password is stored anywhere - the admin is already authenticated, so we issue
    that employee's tokens directly. The frontend keeps the admin's own tokens aside
    for "Back to admin".
    """
    permission_classes = [IsAdmin]

    def post(self, request):
        email = settings.OPEN_AS_EMPLOYEE_EMAIL
        if not email:
            return Response({"detail": "No employee is set for \"Open as Employee\". Set OPEN_AS_EMPLOYEE_EMAIL in backend/.env."}, status=400)
        emp = User.objects.filter(email__iexact=email, role=User.Role.EMPLOYEE, is_active=True).first()
        if not emp:
            return Response({"detail": f"No active employee with email {email} was found."}, status=404)
        refresh = LoginSerializer.get_token(emp)
        return Response({
            "access": str(refresh.access_token),
            "refresh": str(refresh),
            "user": UserSerializer(emp, context={"request": request}).data,
        })
