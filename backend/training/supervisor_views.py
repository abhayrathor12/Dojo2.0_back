from datetime import timedelta

from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.admin_views import (
    StandardPagination, apply_user_filters, dojo_summary, employee_export_response, filter_level, level_count_map,
)
from accounts.models import User
from accounts.permissions import IsAdminOrSupervisor
from accounts.serializers import UserSerializer

from . import review
from .admin_serializers import material_player
from .exports import PENDING_COLS, history_export, table_export
from .reports import _aware, describe_filters, parse_filters
from .models import TestAttempt, TrainingModule


def _abs_photo(request, user):
    return user.photo.url if user.photo else None


class ReviewListSerializer(serializers.ModelSerializer):
    employee = serializers.SerializerMethodField()
    module = serializers.SerializerMethodField()
    reviewed_by_name = serializers.CharField(source="reviewed_by.full_name", default="", read_only=True)
    percent = serializers.IntegerField(read_only=True)

    class Meta:
        model = TestAttempt
        fields = [
            "id", "attempt_no", "score", "total", "percent", "passed", "submitted_at", "review_status",
            "reviewed_at", "reviewed_by_name", "remarks", "level_before", "level_after", "employee", "module",
        ]

    def get_employee(self, obj):
        u = obj.progress.user
        return {"id": u.id, "employee_id": u.employee_id, "full_name": u.full_name, "first_name": u.first_name, "last_name": u.last_name,
                "email": u.email, "level": u.level, "photo": _abs_photo(self.context["request"], u)}

    def get_module(self, obj):
        m = obj.progress.module
        return {"code": m.code, "title": m.title, "category": m.category,
                "required_level": m.required_level, "awards_level": m.awards_level}


class ReviewDetailSerializer(ReviewListSerializer):
    answers = serializers.SerializerMethodField()
    materials_done = serializers.SerializerMethodField()
    other_attempts = serializers.SerializerMethodField()
    allowed_decisions = serializers.SerializerMethodField()
    employee_profile = serializers.SerializerMethodField()

    class Meta(ReviewListSerializer.Meta):
        fields = ReviewListSerializer.Meta.fields + [
            "answers", "materials_done", "other_attempts", "allowed_decisions", "employee_profile",
        ]

    def get_answers(self, obj):
        return [{"question": a.question_text, "selected": a.selected_text, "correct": a.correct_text,
                 "is_correct": a.is_correct} for a in obj.answers.all()]

    def get_materials_done(self, obj):
        done = obj.progress.done_map()
        return [{"id": m.id, "kind": m.kind, "source": m.source, "title": m.title, "done_at": done.get(m.id),
                 "player": material_player(m)}
                for m in obj.progress.module.materials.all()]

    def get_other_attempts(self, obj):
        others = obj.progress.attempts.exclude(pk=obj.pk).select_related("reviewed_by")
        return [{"id": a.id, "attempt_no": a.attempt_no, "score": a.score, "total": a.total, "passed": a.passed,
                 "submitted_at": a.submitted_at, "review_status": a.review_status, "remarks": a.remarks,
                 "reviewed_by_name": a.reviewed_by.full_name if a.reviewed_by else ""} for a in others]

    def get_allowed_decisions(self, obj):
        user = self.context["request"].user
        # Admins decide too when they work from the supervisor dashboard.
        return review.allowed_decisions(obj) if user.role in (User.Role.SUPERVISOR, User.Role.ADMIN) else []

    def get_employee_profile(self, obj):
        return UserSerializer(obj.progress.user, context=self.context).data


def _attempts():
    return TestAttempt.objects.select_related("progress__user", "progress__module", "reviewed_by")


def filter_reviews(params, user):
    """Shared filters for the review queue, history list, summary and exports.

    status=pending|reviewed, from/to (YYYY-MM-DD; submitted date for pending, review date otherwise),
    module=CODE, level=L0..L4 (employee's current level), decision=PROMOTED|APPROVED|REJECTED,
    reviewer=<id>|me (mine=1 also accepted), search=<name/email>.
    """
    qs = _attempts()
    pending = params.get("status", "pending") == "pending"
    date_field = "submitted_at" if pending else "reviewed_at"
    if pending:
        qs = qs.filter(review_status=TestAttempt.Review.PENDING).order_by("submitted_at")
    else:
        qs = qs.exclude(review_status=TestAttempt.Review.PENDING).order_by("-reviewed_at")
        if params.get("decision") in TestAttempt.Review.values:
            qs = qs.filter(review_status=params["decision"])
        reviewer = params.get("reviewer") or ("me" if params.get("mine") == "1" else "")
        if reviewer == "me":
            qs = qs.filter(reviewed_by=user)
        elif reviewer.isdigit():
            qs = qs.filter(reviewed_by_id=int(reviewer))
    f = parse_filters(params)  # validates from/to/module
    if f["from"]:
        qs = qs.filter(**{f"{date_field}__gte": _aware(f["from"])})
    if f["to"]:
        qs = qs.filter(**{f"{date_field}__lte": _aware(f["to"], end=True)})
    if f["module"]:
        qs = qs.filter(progress__module__code=f["module"])
    level = params.get("level") or None
    if level:
        if level not in User.Level.values:
            raise ValidationError({"level": "Unknown level."})
        qs = qs.filter(progress__user__level=level)
    search = params.get("search", "").strip()
    if search:
        qs = qs.filter(Q(progress__user__first_name__icontains=search) | Q(progress__user__last_name__icontains=search)
                       | Q(progress__user__email__icontains=search) | Q(progress__user__employee_id__icontains=search))
    return qs


class ReviewListView(generics.ListAPIView):
    """Paginated queue / history. Filters: see filter_reviews()."""

    permission_classes = [IsAdminOrSupervisor]
    serializer_class = ReviewListSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        return filter_reviews(self.request.query_params, self.request.user)


class ReviewSummaryView(APIView):
    """Totals for the filtered list (same filters)."""

    permission_classes = [IsAdminOrSupervisor]

    def get(self, request):
        rows = list(filter_reviews(request.query_params, request.user)
                    .values_list("review_status", "passed", "score", "total"))
        by = {k: 0 for k in TestAttempt.Review.values}
        for row in rows:
            by[row[0]] += 1
        scored = sum(r[3] for r in rows)
        return Response({
            "total": len(rows),
            "promoted": by["PROMOTED"], "approved": by["APPROVED"], "rejected": by["REJECTED"], "pending": by["PENDING"],
            "pass_rate": round(sum(r[1] for r in rows) * 100 / len(rows)) if rows else None,
            "avg_score": round(sum(r[2] for r in rows) * 100 / scored) if scored else None,
        })


class ReviewersView(APIView):
    """Supervisors, for the 'Reviewed by' filter."""

    permission_classes = [IsAdminOrSupervisor]

    def get(self, request):
        sups = User.objects.filter(role=User.Role.SUPERVISOR).order_by("first_name", "last_name")
        return Response([{"id": u.id, "name": u.full_name, "is_active": u.is_active} for u in sups])


class ReviewExportView(APIView):
    """GET /supervisor/reviews/export/{xlsx|pdf}/ with the history filters (status=pending: the review queue)."""

    permission_classes = [IsAdminOrSupervisor]
    TYPES = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}

    def get(self, request, kind):
        params = request.query_params.copy()
        if params.get("status") == "pending":
            return self._pending(request, kind, params)
        params["status"] = "reviewed"
        rows = [{
            "employee_id": a.progress.user.employee_id or "", "employee": a.progress.user.full_name, "email": a.progress.user.email, "level_now": a.progress.user.level,
            "module": a.progress.module.title, "attempt_no": a.attempt_no, "score": f"{a.score}/{a.total}",
            "passed": a.passed, "submitted_at": a.submitted_at, "decision": a.get_review_status_display(),
            "level_change": f"{a.level_before} to {a.level_after}" if a.review_status == "PROMOTED" else "",
            "reviewed_by": a.reviewed_by.full_name if a.reviewed_by else "", "reviewed_at": a.reviewed_at,
            "remarks": a.remarks,
        } for a in filter_reviews(params, request.user)]
        body = history_export(kind, rows, describe_history_filters(params, request.user))
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
        resp = HttpResponse(body, content_type=self.TYPES[kind])
        resp["Content-Disposition"] = f'attachment; filename="review-history-{stamp}.{kind}"'
        return resp

    def _pending(self, request, kind, params):
        now = timezone.now()
        rows = [{
            "employee_id": a.progress.user.employee_id or "", "employee": a.progress.user.full_name,
            "email": a.progress.user.email, "level_now": a.progress.user.level, "module": a.progress.module.title,
            "attempt_no": a.attempt_no, "score": f"{a.score}/{a.total}", "submitted_at": a.submitted_at,
            "waiting_days": (now - a.submitted_at).days,
        } for a in filter_reviews(params, request.user)]
        parts = ["Waiting for review"]
        if params.get("module"):
            parts.append(params["module"].upper())
        if params.get("search"):
            parts.append(f"Search: {params['search']}")
        body = table_export(kind, "Pending reviews", PENDING_COLS, rows, " / ".join(parts), "tests")
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
        resp = HttpResponse(body, content_type=self.TYPES[kind])
        resp["Content-Disposition"] = f'attachment; filename="pending-reviews-{stamp}.{kind}"'
        return resp


def describe_history_filters(params, user):
    parts = [describe_filters(parse_filters(params))]
    if params.get("level") in User.Level.values:
        parts.append(f"Employees at {params['level']}")
    if params.get("decision") in TestAttempt.Review.values:
        parts.append(TestAttempt.Review(params["decision"]).label)
    reviewer = params.get("reviewer") or ("me" if params.get("mine") == "1" else "")
    if reviewer == "me":
        parts.append(f"Reviewed by {user.full_name}")
    elif reviewer.isdigit():
        r = User.objects.filter(pk=int(reviewer)).first()
        if r:
            parts.append(f"Reviewed by {r.full_name}")
    if params.get("search"):
        parts.append(f"Search: {params['search']}")
    return " / ".join(parts)


class ReviewDetailView(APIView):
    permission_classes = [IsAdminOrSupervisor]

    def get(self, request, pk):
        attempt = get_object_or_404(_attempts().prefetch_related("answers", "progress__module__materials"), pk=pk)
        return Response(ReviewDetailSerializer(attempt, context={"request": request}).data)


class DecideView(APIView):
    permission_classes = [IsAdminOrSupervisor]

    def post(self, request, pk):
        get_object_or_404(TestAttempt, pk=pk)
        review.decide(pk, request.user, request.data.get("decision"), request.data.get("remarks", ""))
        attempt = get_object_or_404(_attempts().prefetch_related("answers"), pk=pk)
        return Response(ReviewDetailSerializer(attempt, context={"request": request}).data)


class SupervisorStatsView(APIView):
    permission_classes = [IsAdminOrSupervisor]

    def get(self, request):
        now = timezone.now()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        employees = User.objects.filter(role=User.Role.EMPLOYEE, is_active=True)
        levels = dict(employees.values_list("level").annotate(n=Count("id")))
        reviewed = TestAttempt.objects.exclude(review_status=TestAttempt.Review.PENDING)
        pending = _attempts().filter(review_status=TestAttempt.Review.PENDING).order_by("submitted_at")
        ctx = {"request": request}
        return Response({
            "pending": pending.count(),
            "reviewed_week": reviewed.filter(reviewed_at__gte=now - timedelta(days=7)).count(),
            "promotions_month": reviewed.filter(review_status=TestAttempt.Review.PROMOTED, reviewed_at__gte=month_start).count(),
            "my_reviews": reviewed.filter(reviewed_by=request.user).count(),
            "employees": employees.count(),
            "by_level": {lvl: levels.get(lvl, 0) for lvl in User.Level.values},
            "advance_dojo": dojo_summary(employees),
            "pending_by_module": [
                {"code": m.code, "title": m.title, "count": m.n}
                for m in TrainingModule.objects.annotate(
                    n=Count("progress__attempts", filter=Q(progress__attempts__review_status="PENDING"))
                ).filter(n__gt=0)
            ],
            "pending_preview": ReviewListSerializer(pending[:5], many=True, context=ctx).data,
            "recent_decisions": ReviewListSerializer(
                _attempts().exclude(review_status=TestAttempt.Review.PENDING).order_by("-reviewed_at")[:5],
                many=True, context=ctx).data,
        })


class SupervisorEmployeeListView(generics.ListAPIView):
    permission_classes = [IsAdminOrSupervisor]
    serializer_class = UserSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        p = self.request.query_params
        qs = User.objects.filter(role=User.Role.EMPLOYEE)
        qs = filter_level(qs, p.get("level"))
        qs = apply_user_filters(qs, p)
        order = {"name": "first_name", "level": "-level", "level_asc": "level", "oldest": "date_joined"}.get(
            p.get("ordering"), "-date_joined")
        return qs.order_by(order, "first_name")


class SupervisorEmployeeExportView(SupervisorEmployeeListView):
    """GET /supervisor/employees/export/{xlsx|pdf}/ with the list's level / status / search / sort."""

    def get(self, request, kind):
        return employee_export_response(self.get_queryset(), request.query_params, kind)


class SupervisorEmployeeCountsView(APIView):
    permission_classes = [IsAdminOrSupervisor]

    def get(self, request):
        qs = apply_user_filters(User.objects.filter(role=User.Role.EMPLOYEE), request.query_params)
        return Response(level_count_map(qs))


class EmployeeProgressView(APIView):
    """Profile (masked ID number) + per-module progress. Supervisors and admins."""

    permission_classes = [IsAdminOrSupervisor]

    def get(self, request, pk):
        user = get_object_or_404(User, pk=pk, role=User.Role.EMPLOYEE)
        return Response({
            "employee": UserSerializer(user, context={"request": request}).data,
            "modules": review.employee_progress(user),
        })
