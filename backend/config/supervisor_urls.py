"""Supervisor API, mounted at /api/supervisor/ (admins can use it too, from the Supervisor view)."""
from django.urls import path, re_path

from training.activity import SupervisorActivityExportView, SupervisorActivityView

from training.supervisor_views import (
    DecideView,
    EmployeeProgressView,
    ReviewDetailView,
    ReviewersView,
    ReviewExportView,
    ReviewListView,
    ReviewSummaryView,
    SupervisorEmployeeCountsView,
    SupervisorEmployeeExportView,
    SupervisorEmployeeListView,
    SupervisorStatsView,
)

urlpatterns = [
    path("activity/", SupervisorActivityView.as_view(), name="sup-activity"),
    re_path(r"^activity/export/(?P<kind>xlsx|pdf)/$", SupervisorActivityExportView.as_view(), name="sup-activity-export"),
    path("stats/", SupervisorStatsView.as_view(), name="sup-stats"),
    path("reviews/", ReviewListView.as_view(), name="sup-reviews"),
    path("reviews/summary/", ReviewSummaryView.as_view(), name="sup-review-summary"),
    re_path(r"^reviews/export/(?P<kind>xlsx|pdf)/$", ReviewExportView.as_view(), name="sup-review-export"),
    path("reviewers/", ReviewersView.as_view(), name="sup-reviewers"),
    path("reviews/<int:pk>/", ReviewDetailView.as_view(), name="sup-review-detail"),
    path("reviews/<int:pk>/decide/", DecideView.as_view(), name="sup-review-decide"),
    path("employees/", SupervisorEmployeeListView.as_view(), name="sup-employees"),
    re_path(r"^employees/export/(?P<kind>xlsx|pdf)/$", SupervisorEmployeeExportView.as_view(), name="sup-employee-export"),
    path("employees/level-counts/", SupervisorEmployeeCountsView.as_view(), name="sup-employee-counts"),
    path("employees/<int:pk>/", EmployeeProgressView.as_view(), name="sup-employee-progress"),
]
