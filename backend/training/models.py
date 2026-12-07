import uuid
from pathlib import Path

from django.db import models
from django.utils import timezone

from accounts.models import User


class TrainingModule(models.Model):
    """One of the 7 trainings shown on the employee dashboard.

    Level modules (L1-L4, then Advance Dojo) unlock sequentially: a module is open when the
    employee's level equals ``required_level``; a supervisor's promotion then
    awards ``awards_level``. General modules (Quality, HR, External) are open
    from the start and never change the level.
    """

    class Category(models.TextChoices):
        LEVEL = "LEVEL", "Level training"
        GENERAL = "GENERAL", "General training"

    code = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=10, choices=Category.choices)
    required_level = models.CharField(
        max_length=2, choices=User.Level.choices, null=True, blank=True,
        help_text="Employee level at which this level module opens.",
    )
    awards_level = models.CharField(
        max_length=2, choices=User.Level.choices, null=True, blank=True,
        help_text="Level given on supervisor promotion.",
    )
    is_optional = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return self.title

    @property
    def is_ready(self):
        """Content complete: at least one material and at least one question."""
        return self.materials.exists() and self.questions.exists()


def material_path(instance, filename):
    ext = Path(filename).suffix.lower()
    return f"training/{instance.module.code.lower()}/{instance.kind.lower()}-{uuid.uuid4().hex[:10]}{ext}"


class TrainingMaterial(models.Model):
    """A study item of a module: a PDF, an image, or a video (uploaded file or external link)."""

    class Kind(models.TextChoices):
        PDF = "PDF", "PDF"
        VIDEO = "VIDEO", "Video"
        IMAGE = "IMAGE", "Image"

    class Source(models.TextChoices):
        FILE = "FILE", "Uploaded file"
        LINK = "LINK", "Link"

    module = models.ForeignKey(TrainingModule, on_delete=models.CASCADE, related_name="materials")
    kind = models.CharField(max_length=5, choices=Kind.choices)
    source = models.CharField(max_length=4, choices=Source.choices, default=Source.FILE)
    title = models.CharField(max_length=150)
    file = models.FileField(upload_to=material_path, blank=True)
    url = models.URLField(max_length=500, blank=True)
    original_name = models.CharField(max_length=255, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.module.code} {self.kind}: {self.title}"


class Question(models.Model):
    module = models.ForeignKey(TrainingModule, on_delete=models.CASCADE, related_name="questions")
    text = models.TextField()
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.text[:60]


class Option(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="options")
    text = models.CharField(max_length=300)
    is_correct = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.text


class ModuleProgress(models.Model):
    """An employee's journey through one module (one row per employee + module)."""

    class Status(models.TextChoices):
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        PENDING_REVIEW = "PENDING_REVIEW", "Pending review"
        REJECTED = "REJECTED", "Retake required"
        COMPLETED = "COMPLETED", "Completed"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="progress")
    module = models.ForeignKey(TrainingModule, on_delete=models.CASCADE, related_name="progress")
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.IN_PROGRESS)
    started_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "module"], name="unique_progress_per_module"),
        ]

    def __str__(self):
        return f"{self.user} · {self.module.code} · {self.status}"

    def done_map(self):
        """{material_id: done_at} for this employee."""
        return dict(self.completions.values_list("material_id", "done_at"))

    @property
    def materials_done(self):
        material_ids = set(self.module.materials.values_list("id", flat=True))
        return bool(material_ids) and material_ids <= set(self.completions.values_list("material_id", flat=True))

    @property
    def steps_total(self):
        return self.module.materials.count() + 1

    @property
    def steps_done(self):
        """Completed materials (that still exist) + a submitted test."""
        n = self.completions.filter(material__module=self.module).count()
        if self.status in (self.Status.PENDING_REVIEW, self.Status.COMPLETED):
            n += 1
        return n


class MaterialCompletion(models.Model):
    progress = models.ForeignKey(ModuleProgress, on_delete=models.CASCADE, related_name="completions")
    material = models.ForeignKey(TrainingMaterial, on_delete=models.CASCADE, related_name="completions")
    done_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["progress", "material"], name="unique_material_completion"),
        ]


class TestAttempt(models.Model):
    """One submitted test. Reviewed by a supervisor (Phase 4)."""

    class Review(models.TextChoices):
        PENDING = "PENDING", "Pending review"
        PROMOTED = "PROMOTED", "Promoted"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    progress = models.ForeignKey(ModuleProgress, on_delete=models.CASCADE, related_name="attempts")
    attempt_no = models.PositiveSmallIntegerField()
    score = models.PositiveSmallIntegerField()
    total = models.PositiveSmallIntegerField()
    passed = models.BooleanField()
    submitted_at = models.DateTimeField(auto_now_add=True)

    review_status = models.CharField(max_length=10, choices=Review.choices, default=Review.PENDING)
    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviews")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    remarks = models.TextField(blank=True)
    level_before = models.CharField(max_length=2, blank=True)
    level_after = models.CharField(max_length=2, blank=True)

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.UniqueConstraint(fields=["progress", "attempt_no"], name="unique_attempt_no"),
        ]

    def __str__(self):
        return f"{self.progress} #{self.attempt_no} {self.score}/{self.total}"

    @property
    def percent(self):
        return round(self.score * 100 / self.total) if self.total else 0


class AttemptAnswer(models.Model):
    """Snapshot of one answered question, so later content edits don't change history."""

    attempt = models.ForeignKey(TestAttempt, on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey(Question, null=True, on_delete=models.SET_NULL)
    selected_option = models.ForeignKey(Option, null=True, on_delete=models.SET_NULL)
    order = models.PositiveSmallIntegerField(default=0)
    question_text = models.TextField()
    selected_text = models.CharField(max_length=300)
    correct_text = models.CharField(max_length=300)
    is_correct = models.BooleanField()

    class Meta:
        ordering = ["order"]
