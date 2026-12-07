from django.http import HttpResponse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdmin

from .exports import to_excel, to_pdf
from .reports import build_report, describe_filters, parse_filters


class ReportView(APIView):
    """GET /api/admin/reports/?from=YYYY-MM-DD&to=YYYY-MM-DD&module=L1"""

    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(build_report(parse_filters(request.query_params)))


class ReportExportView(APIView):
    """GET /api/admin/reports/export/{xlsx|pdf}/ with the same filters."""

    permission_classes = [IsAdmin]
    TYPES = {
        "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", to_excel),
        "pdf": ("application/pdf", to_pdf),
    }

    def get(self, request, kind):
        filters = parse_filters(request.query_params)
        content_type, render = self.TYPES[kind]
        body = render(build_report(filters, include_attempts=True), describe_filters(filters))
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
        resp = HttpResponse(body, content_type=content_type)
        resp["Content-Disposition"] = f'attachment; filename="training-report-{stamp}.{kind}"'
        return resp
