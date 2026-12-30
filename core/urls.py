from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", views.login_view, name="login"),
    path("kayit/", views.register_view, name="register"),
    path("logout/", views.logout_view, name="logout"),
    path("parcels/", views.parcels, name="parcels"),
    path("parcels/new/", views.parcel_form, name="parcel_new"),
    path("parcels/<int:pk>/edit/", views.parcel_form, name="parcel_edit"),
    path("blocks/", views.blocks, name="blocks"),
    path("blocks/new/", views.block_form, name="block_new"),
    path("blocks/<int:pk>/edit/", views.block_form, name="block_edit"),
    path("blocks/<int:pk>/delete/", views.block_delete, name="block_delete"),
    path("crops/", views.crops, name="crops"),
    path("crops/new/", views.crop_form, name="crop_new"),
    path("crops/<int:pk>/edit/", views.crop_form, name="crop_edit"),
    path("crops/<int:pk>/delete/", views.crop_delete, name="crop_delete"),
    path("records/", views.records, name="records"),
    path("data/<slug:kind>/", views.record_list, name="record_list"),
    path("data/<slug:kind>/new/", views.record_new, name="record_new"),
    path("data/<slug:kind>/<int:pk>/edit/", views.record_edit, name="record_edit"),
    path("data/<slug:kind>/<int:pk>/delete/", views.record_delete, name="record_delete"),
    path("api/records/", views.api_records, name="api_records"),
    path("orders/", views.order_list, name="order_list"),
    path("climate/", views.climate, name="climate"),
]
