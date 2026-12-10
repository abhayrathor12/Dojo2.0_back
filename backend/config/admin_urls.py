"""Admin-only API, mounted at /api/admin/."""
from django.urls import path, re_path
from rest_framework.routers import DefaultRouter

from accounts.admin_views import AdminStatsView, EmployeeViewSet, OpenAsEmployeeView, SupervisorViewSet
from training.admin_views import AdminMaterialViewSet, AdminModuleViewSet, AdminQuestionViewSet
from training.activity import ActivityExportView, ActivityView
from training.report_views import ReportExportView, ReportView

router = DefaultRouter(trailing_slash=True)
router.include_root_view = False
router.register("supervisors", SupervisorViewSet, basename="admin-supervisor")
router.register("employees", EmployeeViewSet, basename="admin-employee")
router.register("modules", AdminModuleViewSet, basename="admin-module")
router.register("questions", AdminQuestionViewSet, basename="admin-question")
router.register("materials", AdminMaterialViewSet, basename="admin-material")

urlpatterns = [
    path("stats/", AdminStatsView.as_view(), name="admin-stats"),
    path("open-as-employee/", OpenAsEmployeeView.as_view(), name="admin-open-as-employee"),
    path("reports/", ReportView.as_view(), name="admin-reports"),
    re_path(r"^reports/export/(?P<kind>xlsx|pdf)/$", ReportExportView.as_view(), name="admin-reports-export"),
    path("activity/", ActivityView.as_view(), name="admin-activity"),
    re_path(r"^activity/export/(?P<kind>xlsx|pdf)/$", ActivityExportView.as_view(), name="admin-activity-export"),
    *router.urls,
]
