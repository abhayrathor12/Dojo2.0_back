from pathlib import Path

from django.db import transaction
from rest_framework import serializers

from .media_links import video_player
from .models import Option, Question, TrainingMaterial, TrainingModule

PDF_MAX = 25 * 1024 * 1024
VIDEO_MAX = 500 * 1024 * 1024
VIDEO_EXT = {".mp4", ".webm", ".ogg", ".ogv", ".m4v"}
IMAGE_MAX = 10 * 1024 * 1024
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
PLAYER_TYPE = {"PDF": "pdf", "IMAGE": "image"}


def material_player(obj, request=None):
    """Where/how the frontend shows a material."""
    if obj.source == TrainingMaterial.Source.LINK:
        return video_player(obj.url)
    # Relative URL (/media/...): works whichever host/IP the browser used to reach the app.
    url = obj.file.url if obj.file else ""
    return {"type": PLAYER_TYPE.get(obj.kind, "file"), "url": url}


class MaterialSerializer(serializers.ModelSerializer):
    player = serializers.SerializerMethodField()

    class Meta:
        model = TrainingMaterial
        fields = ["id", "kind", "source", "title", "url", "player", "original_name", "size", "order", "updated_at"]

    def get_player(self, obj):
        return material_player(obj, self.context.get("request"))


class MaterialWriteSerializer(serializers.Serializer):
    """Create (kind required) or update a material.

    PDF and IMAGE: always an uploaded file. VIDEO: uploaded file (source=FILE) or a link (source=LINK).
    On update the file is optional (title-only edit) unless switching to FILE.
    """

    kind = serializers.ChoiceField(choices=TrainingMaterial.Kind.choices, required=False)
    source = serializers.ChoiceField(choices=TrainingMaterial.Source.choices, required=False)
    title = serializers.CharField(max_length=150, required=False)
    file = serializers.FileField(required=False)
    url = serializers.URLField(max_length=500, required=False, allow_blank=True)

    def validate(self, attrs):
        inst = self.instance
        kind = inst.kind if inst else attrs.get("kind")
        if not kind:
            raise serializers.ValidationError({"kind": "Choose PDF, video or image."})
        source = attrs.get("source") or (inst.source if inst else TrainingMaterial.Source.FILE)
        if kind in (TrainingMaterial.Kind.PDF, TrainingMaterial.Kind.IMAGE):
            source = TrainingMaterial.Source.FILE
        title = (attrs.get("title", inst.title if inst else "") or "").strip()
        if not title:
            raise serializers.ValidationError({"title": "Please enter a title."})
        upload, url = attrs.get("file"), (attrs.get("url") or "").strip()

        if source == TrainingMaterial.Source.LINK:
            if not url and not (inst and inst.source == source and inst.url):
                raise serializers.ValidationError({"url": "Paste the video link."})
            if url and not url.lower().startswith(("http://", "https://")):
                raise serializers.ValidationError({"url": "The link must start with http:// or https://"})
        else:
            had_file = inst and inst.source == TrainingMaterial.Source.FILE and inst.file
            if not upload and not had_file:
                raise serializers.ValidationError({"file": "Please choose a file to upload."})
            if upload:
                ext = Path(upload.name).suffix.lower()
                if kind == TrainingMaterial.Kind.VIDEO:
                    if ext not in VIDEO_EXT:
                        raise serializers.ValidationError({"file": "Upload an MP4, WebM or OGG video."})
                    if upload.size > VIDEO_MAX:
                        raise serializers.ValidationError({"file": "Video must be smaller than 500 MB."})
                elif kind == TrainingMaterial.Kind.IMAGE:
                    if ext not in IMAGE_EXT:
                        raise serializers.ValidationError({"file": "Upload a JPG, PNG, WebP or GIF image."})
                    if upload.size > IMAGE_MAX:
                        raise serializers.ValidationError({"file": "Image must be smaller than 10 MB."})
                else:
                    head = upload.read(5)
                    upload.seek(0)
                    if ext != ".pdf" or head != b"%PDF-":
                        raise serializers.ValidationError({"file": "Upload a valid PDF file."})
                    if upload.size > PDF_MAX:
                        raise serializers.ValidationError({"file": "PDF must be smaller than 25 MB."})
        return {"kind": kind, "source": source, "title": title, "file": upload, "url": url}

    def save_material(self, module=None):
        """Create or update; returns the material. Old files are removed after a replace/switch."""
        d = self.validated_data
        inst = self.instance
        old_file = None
        with transaction.atomic():
            if inst is None:
                last = module.materials.order_by("-order").values_list("order", flat=True).first() or 0
                inst = TrainingMaterial(module=module, kind=d["kind"], order=last + 1)
            elif inst.file and (d["file"] or d["source"] == TrainingMaterial.Source.LINK):
                old_file = inst.file.name
            inst.title, inst.source = d["title"], d["source"]
            if d["source"] == TrainingMaterial.Source.LINK:
                if d["url"]:
                    inst.url = d["url"]
                inst.file, inst.original_name, inst.size = None, "", 0
            else:
                inst.url = ""
                if d["file"]:
                    inst.file = d["file"]
                    inst.original_name, inst.size = d["file"].name[:255], d["file"].size
            inst.save()
            inst.module.save(update_fields=["updated_at"])
        if old_file and old_file != inst.file.name:
            TrainingMaterial._meta.get_field("file").storage.delete(old_file)
        return inst


class OptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Option
        fields = ["id", "text", "is_correct"]


class QuestionSerializer(serializers.ModelSerializer):
    options = OptionSerializer(many=True)

    class Meta:
        model = Question
        fields = ["id", "text", "order", "options"]
        read_only_fields = ["order"]

    def validate_text(self, value):
        if not value.strip():
            raise serializers.ValidationError("Question text is required.")
        return value.strip()

    def validate_options(self, options):
        options = [{**o, "text": o["text"].strip()} for o in options]
        if not 2 <= len(options) <= 6:
            raise serializers.ValidationError("Add between 2 and 6 options.")
        if any(not o["text"] for o in options):
            raise serializers.ValidationError("Options cannot be empty.")
        if len({o["text"].lower() for o in options}) != len(options):
            raise serializers.ValidationError("Options must be different from each other.")
        if sum(bool(o.get("is_correct")) for o in options) != 1:
            raise serializers.ValidationError("Mark exactly one option as the correct answer.")
        return options

    def _write_options(self, question, options):
        question.options.all().delete()
        Option.objects.bulk_create(
            Option(question=question, text=o["text"], is_correct=bool(o.get("is_correct")), order=i)
            for i, o in enumerate(options)
        )

    @transaction.atomic
    def create(self, validated_data):
        options = validated_data.pop("options")
        module = validated_data["module"]
        last = module.questions.order_by("-order").values_list("order", flat=True).first() or 0
        question = Question.objects.create(order=last + 1, **validated_data)
        self._write_options(question, options)
        return question

    @transaction.atomic
    def update(self, instance, validated_data):
        options = validated_data.pop("options", None)
        instance.text = validated_data.get("text", instance.text)
        instance.save()
        if options is not None:
            self._write_options(instance, options)
        return instance


class ModuleAdminSerializer(serializers.ModelSerializer):
    materials = MaterialSerializer(many=True, read_only=True)
    question_count = serializers.IntegerField(source="questions.count", read_only=True)
    is_ready = serializers.BooleanField(read_only=True)

    class Meta:
        model = TrainingModule
        fields = [
            "id", "code", "title", "description", "category", "required_level", "awards_level",
            "is_optional", "order", "materials", "question_count", "is_ready", "updated_at",
        ]
        read_only_fields = [
            "id", "code", "category", "required_level", "awards_level", "is_optional", "order",
            "updated_at",
        ]

    def validate_title(self, value):
        if not value.strip():
            raise serializers.ValidationError("Title is required.")
        return value.strip()


class ModuleAdminDetailSerializer(ModuleAdminSerializer):
    questions = QuestionSerializer(many=True, read_only=True)

    class Meta(ModuleAdminSerializer.Meta):
        fields = ModuleAdminSerializer.Meta.fields + ["questions"]
