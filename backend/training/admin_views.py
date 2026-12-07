from django.db import transaction
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from accounts.permissions import IsAdmin

from .admin_serializers import (
    MaterialSerializer,
    MaterialWriteSerializer,
    ModuleAdminDetailSerializer,
    ModuleAdminSerializer,
    QuestionSerializer,
)
from .models import Question, TrainingMaterial, TrainingModule


def _move(obj, siblings, direction):
    """Swap obj with its neighbour in an ordered sibling list and renumber."""
    siblings = list(siblings)
    idx = siblings.index(obj)
    swap = idx - 1 if direction == "up" else idx + 1
    if 0 <= swap < len(siblings):
        siblings[idx], siblings[swap] = siblings[swap], siblings[idx]
        with transaction.atomic():
            for i, item in enumerate(siblings, start=1):
                if item.order != i:
                    item.order = i
                    item.save(update_fields=["order"])


class AdminModuleViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                         mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Admin: the 7 fixed modules - edit title/description, materials and questions."""

    permission_classes = [IsAdmin]
    queryset = TrainingModule.objects.prefetch_related("materials", "questions__options")
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    http_method_names = ["get", "patch", "put", "post", "delete"]

    def get_serializer_class(self):
        return ModuleAdminDetailSerializer if self.action == "retrieve" else ModuleAdminSerializer

    def update(self, request, *args, **kwargs):
        kwargs["partial"] = True
        return super().update(request, *args, **kwargs)
    
    def perform_destroy(self, instance):
        instance.delete()

    # ---- materials: POST /admin/modules/<id>/materials/  (multipart: kind, source, title, file | url)
    @action(detail=True, methods=["post"], url_path="materials")
    def add_material(self, request, pk=None):
        module = self.get_object()
        ser = MaterialWriteSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        material = ser.save_material(module=module)
        return Response(MaterialSerializer(material, context={"request": request}).data, status=status.HTTP_201_CREATED)

    # ---- questions: /admin/modules/<id>/questions/
    @action(detail=True, methods=["get", "post"], url_path="questions")
    def questions(self, request, pk=None):
        module = self.get_object()
        if request.method == "GET":
            return Response(QuestionSerializer(module.questions.prefetch_related("options"), many=True).data)
        ser = QuestionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ser.save(module=module)
        module.save(update_fields=["updated_at"])
        return Response(ser.data, status=status.HTTP_201_CREATED)


class AdminQuestionViewSet(mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAdmin]
    serializer_class = QuestionSerializer
    queryset = Question.objects.prefetch_related("options")

    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        """Move a question up or down: {"direction": "up"|"down"}."""
        question = self.get_object()
        _move(question, question.module.questions.order_by("order", "id"), request.data.get("direction"))
        return Response(QuestionSerializer(question.module.questions.prefetch_related("options"), many=True).data)


class AdminMaterialViewSet(mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """PATCH/DELETE /admin/materials/<id>/ and POST /admin/materials/<id>/move/."""

    permission_classes = [IsAdmin]
    queryset = TrainingMaterial.objects.select_related("module")
    serializer_class = MaterialSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def update(self, request, *args, **kwargs):
        material = self.get_object()
        ser = MaterialWriteSerializer(material, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        material = ser.save_material()
        return Response(MaterialSerializer(material, context={"request": request}).data)

    def perform_destroy(self, instance):
        if instance.file:
            instance.file.delete(save=False)
        instance.delete()

    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        material = self.get_object()
        _move(material, material.module.materials.order_by("order", "id"), request.data.get("direction"))
        return Response(MaterialSerializer(material.module.materials.all(), many=True, context={"request": request}).data)
