from django.contrib import admin
from django.urls import include, path, re_path

from .media import serve_media

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("api/auth/", include("accounts.urls")),
    path("api/training/", include("training.urls")),
    path("api/admin/", include("config.admin_urls")),
    path("api/supervisor/", include("config.supervisor_urls")),
    # Uploaded files, in dev and production (CORS + iframe headers + video Range support).
    re_path(r"^media/(?P<path>.+)$", serve_media, name="media"),
]
