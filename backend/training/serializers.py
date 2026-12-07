from rest_framework import serializers

from .admin_serializers import material_player
from .models import ModuleProgress, TestAttempt, TrainingMaterial, TrainingModule
from .services import LOCKED, is_preview, module_state


class ModuleCardSerializer(serializers.ModelSerializer):
    """Dashboard card. Expects context: request, progress_map {module_id: progress}."""

    status = serializers.SerializerMethodField()
    lock_reason = serializers.SerializerMethodField()
    steps_done = serializers.SerializerMethodField()
    steps_total = serializers.SerializerMethodField()
    is_ready = serializers.SerializerMethodField()

    class Meta:
        model = TrainingModule
        fields = [
            "id", "code", "title", "description", "category", "required_level",
            "awards_level", "is_optional", "order", "status", "lock_reason", "steps_done", "steps_total", "is_ready",
        ]

    def _progress(self, obj):
        return self.context.get("progress_map", {}).get(obj.id)

    def get_is_ready(self, obj):
        return len(obj.materials.all()) > 0 and len(obj.questions.all()) > 0

    def get_steps_total(self, obj):
        return len(obj.materials.all()) + 1

    def get_status(self, obj):
        user = self.context["request"].user
        if user.role not in (user.Role.EMPLOYEE, user.Role.ADMIN):  # admins: preview states
            return None
        return module_state(user, obj, self._progress(obj), ready=self.get_is_ready(obj))

    def get_lock_reason(self, obj):
        return f"Unlocks after promotion to {obj.required_level}" if self.get_status(obj) == LOCKED else ""

    def get_steps_done(self, obj):
        p = self._progress(obj)
        if self.get_status(obj) == "completed":
            return self.get_steps_total(obj)
        return p.steps_done if p else 0


class AttemptSerializer(serializers.ModelSerializer):
    reviewed_by_name = serializers.CharField(source="reviewed_by.full_name", default="", read_only=True)
    percent = serializers.IntegerField(read_only=True)

    class Meta:
        model = TestAttempt
        fields = [
            "id", "attempt_no", "score", "total", "percent", "passed", "submitted_at",
            "review_status", "remarks", "reviewed_at", "reviewed_by_name", "level_after",
        ]


class MaterialPublicSerializer(serializers.ModelSerializer):
    """Material as the employee sees it. Context: request, done_map {material_id: done_at}."""

    player = serializers.SerializerMethodField()
    done_at = serializers.SerializerMethodField()

    class Meta:
        model = TrainingMaterial
        fields = ["id", "kind", "source", "title", "size", "player", "done_at"]

    def get_player(self, obj):
        return material_player(obj, self.context.get("request"))

    def get_done_at(self, obj):
        return self.context.get("done_map", {}).get(obj.id)


class ModuleDetailSerializer(serializers.ModelSerializer):
    """Module page for the employee. Context: request, progress, state."""

    status = serializers.SerializerMethodField()
    materials = serializers.SerializerMethodField()
    question_count = serializers.IntegerField(source="questions.count")
    can_take_test = serializers.SerializerMethodField()
    attempts = serializers.SerializerMethodField()

    class Meta:
        model = TrainingModule
        fields = [
            "id", "code", "title", "description", "category", "required_level", "awards_level",
            "is_optional", "status", "materials", "question_count", "can_take_test", "attempts",
        ]

    def get_status(self, obj):
        return self.context["state"]

    def get_materials(self, obj):
        p = self.context.get("progress")
        ctx = {**self.context, "done_map": p.done_map() if p else {}}
        return MaterialPublicSerializer(obj.materials.all(), many=True, context=ctx).data

    def get_can_take_test(self, obj):
        if is_preview(self.context["request"].user):
            return obj.questions.exists()
        p = self.context.get("progress")
        return bool(p and p.materials_done and self.context["state"] in ("in_progress", "rejected")
                    and obj.questions.exists())

    def get_attempts(self, obj):
        p = self.context.get("progress")
        if not p:
            return []
        return AttemptSerializer(p.attempts.select_related("reviewed_by"), many=True).data


class TestQuestionSerializer(serializers.Serializer):
    """Question for the test screen - never exposes the correct answer."""

    id = serializers.IntegerField()
    text = serializers.CharField()
    options = serializers.SerializerMethodField()

    def get_options(self, obj):
        return [{"id": o.id, "text": o.text} for o in obj.options.all()]

