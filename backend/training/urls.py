from django.urls import path

from .views import MarkItemDoneView, ModuleDetailView, ModuleListView, SubmitTestView, TestView

urlpatterns = [
    path("modules/", ModuleListView.as_view(), name="module-list"),
    path("modules/<str:code>/", ModuleDetailView.as_view(), name="module-detail"),
    path("modules/<str:code>/materials/<int:material_id>/done/", MarkItemDoneView.as_view(), name="module-material-done"),
    path("modules/<str:code>/test/", TestView.as_view(), name="module-test"),
    path("modules/<str:code>/test/submit/", SubmitTestView.as_view(), name="module-test-submit"),
]
