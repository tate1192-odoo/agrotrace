from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "AgroTrace yönetim"
admin.site.site_title = "AgroTrace"
admin.site.index_title = "Veri yönetimi"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("core.urls")),
]
