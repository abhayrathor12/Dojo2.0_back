"""Training activity report (admin + supervisor): employees who worked on the chosen trainings in a period.

One row per employee + training with any activity in the period: started it, read or
watched material, gave a test, or had a test reviewed.
"""
from datetime import timedelta

from django.db.models import Count, Max, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsAdmin, IsAdminOrSupervisor

from .exports import table_export
from .models import ModuleProgress, TestAttempt, TrainingModule
from .reports import _aware, _parse_date

R = TestAttempt.Review
PERIOD_LABELS = {"7d": "Last 7 days", "last_week": "Last week", "last_month": "Last month", "custom": "Custom"}


def resolve_period(params):
    """-> (label, from_date, to_date). Presets are computed on the server so exports match the page."""
    period = params.get("period") or "7d"
    today = timezone.localdate()
    if period == "7d":
        start, end = today - timedelta(days=6), today
    elif period == "last_week":
        this_monday = today - timedelta(days=today.weekday())
        start, end = this_monday - timedelta(days=7), this_monday - timedelta(days=1)
    elif period == "last_month":
        end = today.replace(day=1) - timedelta(days=1)
        start = end.replace(day=1)
    elif period == "custom":
        start = _parse_date(params.get("from"), "from")
        end = _parse_date(params.get("to"), "to")
        if not start or not end:
            raise ValidationError({"from": "Choose both a From and a To date."})
        if start > end:
            raise ValidationError({"from": "From date must be before To date."})
    else:
        raise ValidationError({"period": "Unknown period."})
    return PERIOD_LABELS[period], start, end


NOT_STARTED = "L0"  # pseudo option: employees who have not started any training


def resolve_modules(params):
    """-> (modules, include_not_started)."""
    codes = [c.strip().upper() for c in (params.get("modules") or "").split(",") if c.strip()]
    not_started = NOT_STARTED in codes
    codes = [c for c in codes if c != NOT_STARTED]
    modules = TrainingModule.objects.all()
    if codes:
        modules = modules.filter(code__in=codes)
        unknown = set(codes) - set(modules.values_list("code", flat=True))
        if unknown:
            raise ValidationError({"modules": f"Unknown training: {', '.join(sorted(unknown))}."})
    elif not_started:
        modules = modules.none()  # only "L0" chosen
    return list(modules.order_by("order")), not_started


def _result(progress, last):
    if last is None:
        done, total = progress.n_done, progress.n_materials
        return "in_progress", f"In progress ({done}/{total} material)" if total else "In progress"
    if last.review_status == R.PROMOTED:
        return "promoted", f"Promoted {last.level_before} → {last.level_after}"
    if last.review_status == R.APPROVED:
        return "approved", "Approved"
    if last.review_status == R.REJECTED:
        return "rejected", "Rejected – retake"
    return "pending", "Pending review"


def build_activity(params):
    label, start, end = resolve_period(params)
    modules, not_started = resolve_modules(params)
    lo, hi = _aware(start), _aware(end, end=True)

    active = (
        Q(started_at__range=(lo, hi))
        | Q(completions__done_at__range=(lo, hi))
        | Q(attempts__submitted_at__range=(lo, hi))
        | Q(attempts__reviewed_at__range=(lo, hi))
    )
    ids = (ModuleProgress.objects.filter(user__role=User.Role.EMPLOYEE, module__in=modules)
           .filter(active).values_list("id", flat=True).distinct())
    progresses = (
        ModuleProgress.objects.filter(id__in=list(ids))
        .select_related("user", "module")
        .annotate(n_done=Count("completions", distinct=True), n_materials=Count("module__materials", distinct=True),
                  n_attempts=Count("attempts", distinct=True), last_done=Max("completions__done_at"))
    )
    latest = {}
    for a in (TestAttempt.objects.filter(progress__in=progresses).select_related("reviewed_by")
              .order_by("progress_id", "-attempt_no")):
        latest.setdefault(a.progress_id, a)

    rows = []
    for p in progresses:
        last = latest.get(p.id)
        key, text = _result(p, last)
        stamps = [p.started_at, p.last_done] + ([last.submitted_at, last.reviewed_at] if last else [])
        u = p.user
        rows.append({
            "user_id": u.id, "employee_id": u.employee_id or "", "name": u.full_name, "email": u.email, "mobile": u.mobile, "level": u.level,
            "registered": u.date_joined, "module": p.module.code, "training": p.module.title, "module_order": p.module.order,
            "started": p.started_at,
            "materials": f"{p.n_done}/{p.n_materials}",
            "attempts": p.n_attempts,
            "score": f"{last.score}/{last.total} ({last.percent}%)" if last else "—",
            "result_key": key, "result": text,
            "reviewed_by": last.reviewed_by.full_name if last and last.reviewed_by else "",
            "test_date": last.submitted_at if last else None,
            "last_activity": max(s for s in stamps if s),
        })
    rows.sort(key=lambda r: (r["module_order"], r["name"].lower()))

    if not_started:
        # Employees who have done nothing yet: no training started at all (any date).
        idle = (User.objects.filter(role=User.Role.EMPLOYEE, progress__isnull=True)
                .order_by("first_name", "last_name"))
        rows = [{
            "user_id": u.id, "employee_id": u.employee_id or "", "name": u.full_name, "email": u.email, "mobile": u.mobile, "level": u.level,
            "registered": u.date_joined, "module": NOT_STARTED, "training": "No training started", "module_order": -1,
            "started": None, "materials": "—", "attempts": 0, "score": "—",
            "result_key": "not_started", "result": "Not started", "reviewed_by": "", "test_date": None,
            "last_activity": u.last_login,
        } for u in idle] + rows

    counts = {k: 0 for k in ("not_started", "promoted", "approved", "rejected", "pending", "in_progress")}
    for r in rows:
        counts[r["result_key"]] += 1
    all_selected = not_started and len(modules) == TrainingModule.objects.count()
    chosen = (["L0 (not started)"] if not_started else []) + [m.title for m in modules]
    return {
        "period": {"label": label, "from": start.isoformat(), "to": end.isoformat()},
        "modules": ([NOT_STARTED] if not_started else []) + [m.code for m in modules],
        "filters_text": f"{label} ({start:%d %b %Y} – {end:%d %b %Y}) · "
                        + ("All trainings" if all_selected else ", ".join(chosen)),
        "summary": {"rows": len(rows), "employees": len({r["user_id"] for r in rows}),
                    "tested": sum(1 for r in rows if r["attempts"]), **counts},
        "rows": rows,
    }


ACTIVITY_COLS = [
    ("Emp ID", "employee_id", 14), ("Employee", "name", 32), ("Email", "email", 34), ("Mobile", "mobile", 0), ("Current level", "level", 14),
    ("Training", "training", 26), ("Started", "started", 0), ("Material done", "materials", 16),
    ("Tests given", "attempts", 13), ("Last score", "score", 22), ("Result", "result", 32),
    ("Reviewed by", "reviewed_by", 26), ("Test date", "test_date", 26), ("Registered", "registered", 0),
    ("Last activity", "last_activity", 0),
]


class ActivityView(APIView):
    """GET /api/admin/activity/?period=7d|last_week|last_month|custom&from=&to=&modules=L1,L2"""

    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(build_activity(request.query_params))


class ActivityExportView(APIView):
    """GET /api/admin/activity/export/{xlsx|pdf}/ with the same filters."""

    permission_classes = [IsAdmin]
    TYPES = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}

    def get(self, request, kind):
        data = build_activity(request.query_params)
        body = table_export(kind, "Training activity report", ACTIVITY_COLS, data["rows"], data["filters_text"], "rows")
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
        resp = HttpResponse(body, content_type=self.TYPES[kind])
        resp["Content-Disposition"] = f'attachment; filename="training-activity-{stamp}.{kind}"'
        return resp


class SupervisorActivityView(ActivityView):
    """Same report for supervisors: /api/supervisor/activity/."""

    permission_classes = [IsAdminOrSupervisor]


class SupervisorActivityExportView(ActivityExportView):
    permission_classes = [IsAdminOrSupervisor]
