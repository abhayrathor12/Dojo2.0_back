"""Admin reports: one builder feeds the JSON page, the Excel export and the PDF export."""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

from django.db.models import Count
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.models import User

from .models import ModuleProgress, TestAttempt, TrainingModule

R = TestAttempt.Review


def _parse_date(value, name):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({name: "Use the format YYYY-MM-DD."})


def parse_filters(params):
    start = _parse_date(params.get("from"), "from")
    end = _parse_date(params.get("to"), "to")
    if start and end and start > end:
        raise ValidationError({"from": "Start date must be before end date."})
    module = (params.get("module") or "").upper() or None
    if module and not TrainingModule.objects.filter(code=module).exists():
        raise ValidationError({"module": "Unknown training."})
    return {"from": start, "to": end, "module": module}


def _aware(d, end=False):
    return timezone.make_aware(datetime.combine(d, time.max if end else time.min)) if d else None


def _pct(part, whole):
    return round(part * 100 / whole) if whole else None


def build_report(filters, include_attempts=False):
    start, end = _aware(filters["from"]), _aware(filters["to"], end=True)

    employees = User.objects.filter(role=User.Role.EMPLOYEE)

    attempts = TestAttempt.objects.select_related("progress__user", "progress__module", "reviewed_by") \
        .filter(progress__user__in=employees)
    if filters["module"]:
        attempts = attempts.filter(progress__module__code=filters["module"])
    submitted = attempts
    if start:
        submitted = submitted.filter(submitted_at__gte=start)
    if end:
        submitted = submitted.filter(submitted_at__lte=end)
    reviewed = attempts.exclude(review_status=R.PENDING)
    if start:
        reviewed = reviewed.filter(reviewed_at__gte=start)
    if end:
        reviewed = reviewed.filter(reviewed_at__lte=end)

    submitted_list = list(submitted)
    reviewed_list = list(reviewed)
    decisions = Counter(a.review_status for a in reviewed_list)
    n_sub = len(submitted_list)
    n_pass = sum(a.passed for a in submitted_list)

    # ---- per-module rows
    modules = TrainingModule.objects.filter(is_active=True)
    if filters["module"]:
        modules = modules.filter(code=filters["module"])
    progress_counts = defaultdict(Counter)
    for module_id, status_, n in (ModuleProgress.objects.filter(user__in=employees)
                                  .values_list("module_id", "status").annotate(n=Count("id"))):
        progress_counts[module_id][status_] = n
    by_module = defaultdict(list)
    for a in submitted_list:
        by_module[a.progress.module_id].append(a)
    module_rows = []
    for m in modules:
        pc = progress_counts[m.id]
        sub = by_module[m.id]
        first = [a for a in sub if a.attempt_no == 1]
        started = sum(pc.values())
        module_rows.append({
            "code": m.code, "title": m.title, "category": m.category,
            "started": started,
            "in_progress": pc[ModuleProgress.Status.IN_PROGRESS],
            "pending": pc[ModuleProgress.Status.PENDING_REVIEW],
            "retake": pc[ModuleProgress.Status.REJECTED],
            "completed": pc[ModuleProgress.Status.COMPLETED],
            "completion_rate": _pct(pc[ModuleProgress.Status.COMPLETED], started),
            "submitted": len(sub),
            "pass_rate": _pct(sum(a.passed for a in sub), len(sub)),
            "first_try_pass_rate": _pct(sum(a.passed for a in first), len(first)),
            "avg_score": _pct(sum(a.score for a in sub), sum(a.total for a in sub)),
        })

    # ---- weekly activity (Monday-based weeks)
    today = timezone.localdate()
    w_end = filters["to"] or today
    if filters["from"]:
        w_start = filters["from"]
    else:
        first_sub = min((timezone.localtime(a.submitted_at).date() for a in submitted_list), default=w_end)
        w_start = max(first_sub, w_end - timedelta(weeks=11))
    w_start -= timedelta(days=w_start.weekday())
    weeks = []
    cursor = w_start
    while cursor <= w_end and len(weeks) < 60:
        weeks.append(cursor)
        cursor += timedelta(weeks=1)
    sub_week = Counter(_week(a.submitted_at) for a in submitted_list)
    promo_week = Counter(_week(a.reviewed_at) for a in reviewed_list if a.review_status == R.PROMOTED)
    weekly = [{"week_start": w.isoformat(), "submitted": sub_week[w], "promotions": promo_week[w]} for w in weeks]

    # ---- promotions + supervisor activity
    promotions = [
        {"employee": a.progress.user.full_name, "email": a.progress.user.email,
         "from_level": a.level_before, "to_level": a.level_after, "module": a.progress.module.title,
         "score": f"{a.score}/{a.total}", "reviewed_by": a.reviewed_by.full_name if a.reviewed_by else "",
         "reviewed_at": a.reviewed_at, "remarks": a.remarks}
        for a in sorted(reviewed_list, key=lambda a: a.reviewed_at, reverse=True) if a.review_status == R.PROMOTED
    ]
    sup = defaultdict(Counter)
    for a in reviewed_list:
        sup[a.reviewed_by.full_name if a.reviewed_by else "—"][a.review_status] += 1
    supervisors = sorted(
        ({"name": k, "reviews": sum(v.values()), "promoted": v[R.PROMOTED], "approved": v[R.APPROVED],
          "rejected": v[R.REJECTED]} for k, v in sup.items()),
        key=lambda r: -r["reviews"],
    )

    all_emps = User.objects.filter(role=User.Role.EMPLOYEE)
    levels = dict(all_emps.values_list("level").annotate(n=Count("id")))
    report = {
        "filters": {k: (v.isoformat() if isinstance(v, date) else v) for k, v in filters.items()},
        "generated_at": timezone.now(),
        "summary": {
            "employees": employees.count(),
            "active_employees": employees.filter(is_active=True).count(),
            "submitted": n_sub,
            "passed": n_pass,
            "pass_rate": _pct(n_pass, n_sub),
            "avg_score": _pct(sum(a.score for a in submitted_list), sum(a.total for a in submitted_list)),
            "reviewed": len(reviewed_list),
            "promotions": decisions[R.PROMOTED],
            "approvals": decisions[R.APPROVED],
            "retakes": decisions[R.REJECTED],
            "pending_now": attempts.filter(review_status=R.PENDING).count(),
        },
        "by_level": {lvl: levels.get(lvl, 0) for lvl in User.Level.values},
        "modules": module_rows,
        "weekly": weekly,
        "promotions": promotions[:100],
        "promotions_total": len(promotions),
        "supervisors": supervisors,
    }
    if include_attempts:
        report["all_promotions"] = promotions
        report["attempts"] = [
            {"employee_id": a.progress.user.employee_id or "", "employee": a.progress.user.full_name, "email": a.progress.user.email, "level_now": a.progress.user.level,
             "module": a.progress.module.title, "attempt_no": a.attempt_no, "score": a.score, "total": a.total,
             "passed": a.passed, "submitted_at": a.submitted_at, "review_status": a.get_review_status_display(),
             "reviewed_by": a.reviewed_by.full_name if a.reviewed_by else "", "reviewed_at": a.reviewed_at,
             "remarks": a.remarks}
            for a in sorted(submitted_list, key=lambda a: a.submitted_at, reverse=True)
        ]
        report["employee_rows"] = [
            {"name": u.full_name, "email": u.email, "mobile": u.mobile, "level": u.level,
             "active": u.is_active, "joined": u.date_joined}
            for u in employees.order_by("first_name", "last_name")
        ]
    return report


def _week(dt):
    d = timezone.localtime(dt).date()
    return d - timedelta(days=d.weekday())


def describe_filters(f):
    parts = []
    if f["from"] or f["to"]:
        parts.append(f"{f['from'] or 'beginning'} to {f['to'] or 'today'}")
    else:
        parts.append("All time")
    if f["module"]:
        parts.append(TrainingModule.objects.get(code=f["module"]).title)
    return " · ".join(parts)
