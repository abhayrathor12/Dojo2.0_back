from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsEmployeeOrAdmin

from . import services
from .models import ModuleProgress, TrainingModule
from .serializers import (
    AttemptSerializer,
    ModuleCardSerializer,
    ModuleDetailSerializer,
    TestQuestionSerializer,
)


class ModuleListView(generics.ListAPIView):
    """All active modules; for employees each carries its state and steps done."""

    serializer_class = ModuleCardSerializer

    def get_queryset(self):
        return TrainingModule.objects.filter(is_active=True).prefetch_related("materials", "questions")

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        user = self.request.user
        ctx["progress_map"] = {p.module_id: p for p in ModuleProgress.objects.filter(user=user)} \
            if user.role == user.Role.EMPLOYEE else {}
        return ctx


def _detail_response(request, code):
    module, progress, state = services.get_open_module(request.user, code)
    ctx = {"request": request, "progress": progress, "state": state}
    return Response(ModuleDetailSerializer(module, context=ctx).data)


class ModuleDetailView(APIView):
    permission_classes = [IsEmployeeOrAdmin]

    def get(self, request, code):
        return _detail_response(request, code)


class MarkItemDoneView(APIView):
    permission_classes = [IsEmployeeOrAdmin]

    def post(self, request, code, material_id):
        services.mark_material_done(request.user, code, material_id)
        return _detail_response(request, code)


class TestView(APIView):
    permission_classes = [IsEmployeeOrAdmin]

    def get(self, request, code):
        module, questions = services.get_test(request.user, code)
        return Response({
            "module": {"code": module.code, "title": module.title},
            "questions": TestQuestionSerializer(questions, many=True).data,
        })


class SubmitTestView(APIView):
    permission_classes = [IsEmployeeOrAdmin]

    def post(self, request, code):
        attempt = services.submit_test(request.user, code, request.data.get("answers"))
        return Response(AttemptSerializer(attempt).data, status=status.HTTP_201_CREATED)
