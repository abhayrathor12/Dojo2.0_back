"""Supervisor review of submitted tests: promote / approve / reject."""
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.models import User

from .models import ModuleProgress, TestAttempt, TrainingModule
from .services import module_state

PROMOTE, APPROVE, REJECT = "PROMOTE", "APPROVE", "REJECT"


def allowed_decisions(attempt):
    """Which buttons the supervisor gets for this attempt."""
    if attempt.review_status != TestAttempt.Review.PENDING:
        return []
    module = attempt.progress.module
    # Level trainings that give a level are promoted; the rest (incl. Advance Dojo) are approved.
    positive = PROMOTE if module.category == TrainingModule.Category.LEVEL and module.awards_level else APPROVE
    return [positive, REJECT]


def decide(attempt_id, reviewer, decision, remarks=""):
    remarks = (remarks or "").strip()
    with transaction.atomic():
        attempt = (TestAttempt.objects.select_for_update()
                   .select_related("progress__module", "progress__user").get(pk=attempt_id))
        progress = ModuleProgress.objects.select_for_update().get(pk=attempt.progress_id)
        employee = User.objects.select_for_update().get(pk=progress.user_id)
        module = progress.module

        if attempt.review_status != TestAttempt.Review.PENDING or progress.status != ModuleProgress.Status.PENDING_REVIEW:
            raise ValidationError({"detail": "This test has already been reviewed."})
        if decision not in allowed_decisions(attempt):
            raise ValidationError({"decision": "This decision is not available for this training."})
        if decision == REJECT and not remarks:
            raise ValidationError({"remarks": "Please tell the employee why they need to retake the test."})

        now = timezone.now()
        attempt.reviewed_by = reviewer
        attempt.reviewed_at = now
        attempt.remarks = remarks
        attempt.level_after = employee.level

        if decision == REJECT:
            attempt.review_status = TestAttempt.Review.REJECTED
            progress.status = ModuleProgress.Status.REJECTED
        else:
            if decision == PROMOTE:
                if employee.level != module.required_level:
                    raise ValidationError({"detail": f"{employee.full_name} is no longer at {module.required_level}, so this promotion can't be applied."})
                employee.level = module.awards_level
                employee.save(update_fields=["level"])
                attempt.review_status = TestAttempt.Review.PROMOTED
                attempt.level_after = module.awards_level
            else:
                attempt.review_status = TestAttempt.Review.APPROVED
            progress.status = ModuleProgress.Status.COMPLETED
            progress.completed_at = now

        attempt.save()
        progress.save(update_fields=["status", "completed_at", "updated_at"])
        return attempt


def employee_progress(user):
    """Per-module summary for one employee (used by supervisor and admin)."""
    progress = {p.module_id: p for p in ModuleProgress.objects.filter(user=user).prefetch_related("attempts__reviewed_by")}
    rows = []
    for m in TrainingModule.objects.filter(is_active=True).prefetch_related("materials", "questions"):
        p = progress.get(m.id)
        n_materials = len(m.materials.all())
        ready = n_materials > 0 and len(m.questions.all()) > 0
        state = module_state(user, m, p, ready=ready)
        attempts = list(p.attempts.all()) if p else []
        latest = attempts[0] if attempts else None
        rows.append({
            "code": m.code, "title": m.title, "category": m.category, "awards_level": m.awards_level,
            "is_optional": m.is_optional, "status": state,
            "steps_total": n_materials + 1,
            "steps_done": n_materials + 1 if state == "completed" else (p.steps_done if p else 0),
            "attempts": len(attempts),
            "started_at": p.started_at if p else None,
            "completed_at": p.completed_at if p else None,
            "latest_attempt": None if not latest else {
                "id": latest.id, "attempt_no": latest.attempt_no, "score": latest.score, "total": latest.total,
                "passed": latest.passed, "submitted_at": latest.submitted_at,
                "review_status": latest.review_status, "remarks": latest.remarks,
                "reviewed_by_name": latest.reviewed_by.full_name if latest.reviewed_by else "",
                "reviewed_at": latest.reviewed_at,
            },
        })
    return rows
