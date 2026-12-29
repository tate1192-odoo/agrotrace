from django.contrib import admin
from django.urls import include, path

# Branding lives in settings.UNFOLD (SITE_TITLE / SITE_HEADER) and
# templates/admin/base_site.html.
urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("core.urls")),
]
