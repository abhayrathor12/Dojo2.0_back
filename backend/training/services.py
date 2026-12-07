"""Business rules for an employee working through a training module."""
from django.db import transaction
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import AttemptAnswer, MaterialCompletion, ModuleProgress, TestAttempt, TrainingModule

# Employee-facing states of a module card / page.
LOCKED = "locked"              # level module not yet reachable
UNAVAILABLE = "unavailable"    # admin hasn't finished uploading content
NOT_STARTED = "not_started"
IN_PROGRESS = "in_progress"
PENDING_REVIEW = "pending_review"
REJECTED = "rejected"          # supervisor asked for a retake
COMPLETED = "completed"

_FROM_PROGRESS = {
    ModuleProgress.Status.IN_PROGRESS: IN_PROGRESS,
    ModuleProgress.Status.PENDING_REVIEW: PENDING_REVIEW,
    ModuleProgress.Status.REJECTED: REJECTED,
    ModuleProgress.Status.COMPLETED: COMPLETED,
}
WORKABLE = {NOT_STARTED, IN_PROGRESS, REJECTED}


def is_preview(user):
    """Admins open the employee pages as a preview: everything open, nothing saved."""
    return user.role == user.Role.ADMIN


def module_state(user, module, progress=None, ready=None):
    if is_preview(user):
        return NOT_STARTED if (module.is_ready if ready is None else ready) else UNAVAILABLE
    if progress and progress.status == ModuleProgress.Status.COMPLETED:
        return COMPLETED
    if module.category == TrainingModule.Category.LEVEL:
        if module.awards_level and user.level_number >= int(module.awards_level[1]):
            return COMPLETED
        if user.level != module.required_level:
            return LOCKED
    if progress:
        return _FROM_PROGRESS[progress.status]
    if not (module.is_ready if ready is None else ready):
        return UNAVAILABLE
    return NOT_STARTED


def get_open_module(user, code):
    """Module the employee may view; raises for locked / not-yet-available ones."""
    module = TrainingModule.objects.filter(code=code.upper(), is_active=True).first()
    if not module:
        raise PermissionDenied("Training not found.")
    progress = ModuleProgress.objects.filter(user=user, module=module).first()
    state = module_state(user, module, progress)
    if state == LOCKED:
        raise PermissionDenied(f"This training unlocks after promotion to {module.required_level}.")
    if state == UNAVAILABLE:
        raise PermissionDenied("This training's content is not available yet. Please check back later.")
    return module, progress, state


def mark_material_done(user, code, material_id):
    """Record that the employee opened/finished a material (idempotent)."""
    with transaction.atomic():
        module, _, state = get_open_module(user, code)
        material = module.materials.filter(pk=material_id).first()
        if not material:
            raise ValidationError({"detail": "This item is not available."})
        if is_preview(user) or state not in WORKABLE:
            return None  # read-only (pending/completed): viewing is fine, nothing to record
        progress, _ = ModuleProgress.objects.select_for_update().get_or_create(user=user, module=module)
        MaterialCompletion.objects.get_or_create(progress=progress, material=material)
        progress.save(update_fields=["updated_at"])
        return progress


def _require_test_access(user, code):
    module, progress, state = get_open_module(user, code)
    if is_preview(user):
        questions = list(module.questions.prefetch_related("options"))
        if not questions:
            raise ValidationError({"detail": "This test has no questions yet."})
        return module, None, questions
    if state not in (IN_PROGRESS, REJECTED) or not progress:
        if state == PENDING_REVIEW:
            raise ValidationError({"detail": "Your test is waiting for supervisor review."})
        if state == COMPLETED:
            raise ValidationError({"detail": "You have already completed this training."})
        raise ValidationError({"detail": "Finish all the study material before taking the test."})
    if not progress.materials_done:
        raise ValidationError({"detail": "Finish all the study material before taking the test."})
    questions = list(module.questions.prefetch_related("options"))
    if not questions:
        raise ValidationError({"detail": "This test has no questions yet."})
    return module, progress, questions


def get_test(user, code):
    module, _, questions = _require_test_access(user, code)
    return module, questions


def submit_test(user, code, answers):
    """answers: {question_id: option_id}. Every question must be answered."""
    if is_preview(user):
        raise ValidationError({"detail": "Preview mode: admins can look at the test but cannot submit it. Nothing was saved."})
    if not isinstance(answers, dict):
        raise ValidationError({"answers": "Invalid answers."})
    answers = {str(k): v for k, v in answers.items()}

    with transaction.atomic():
        module, progress, questions = _require_test_access(user, code)
        progress = ModuleProgress.objects.select_for_update().get(pk=progress.pk)
        if progress.status not in (ModuleProgress.Status.IN_PROGRESS, ModuleProgress.Status.REJECTED):
            raise ValidationError({"detail": "This test was already submitted."})

        graded, missing = [], []
        for i, q in enumerate(questions):
            options = {str(o.id): o for o in q.options.all()}
            chosen = options.get(str(answers.get(str(q.id), "")))
            if not chosen:
                missing.append(i + 1)
                continue
            correct = next((o for o in options.values() if o.is_correct), None)
            graded.append((i, q, chosen, correct))
        if missing:
            raise ValidationError({"answers": f"Please answer question {', '.join(map(str, missing))}."})

        score = sum(1 for *_, chosen, correct in graded if chosen.is_correct)
        attempt = TestAttempt.objects.create(
            progress=progress,
            attempt_no=progress.attempts.count() + 1,
            score=score,
            total=len(questions),
            passed=score == len(questions),
            level_before=user.level,
        )
        AttemptAnswer.objects.bulk_create(
            AttemptAnswer(
                attempt=attempt, question=q, selected_option=chosen, order=i,
                question_text=q.text, selected_text=chosen.text,
                correct_text=correct.text if correct else "", is_correct=chosen.is_correct,
            )
            for i, q, chosen, correct in graded
        )
        progress.status = ModuleProgress.Status.PENDING_REVIEW
        progress.save(update_fields=["status", "updated_at"])
        return attempt
