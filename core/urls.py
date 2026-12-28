from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("parcels/", views.parcels, name="parcels"),
    path("parcels/new/", views.parcel_form, name="parcel_new"),
    path("parcels/<int:pk>/edit/", views.parcel_form, name="parcel_edit"),
    path("records/", views.records, name="records"),
    path("data/<slug:kind>/", views.record_list, name="record_list"),
    path("data/<slug:kind>/new/", views.record_new, name="record_new"),
    path("data/<slug:kind>/<int:pk>/edit/", views.record_edit, name="record_edit"),
    path("data/<slug:kind>/<int:pk>/delete/", views.record_delete, name="record_delete"),
    path("api/records/", views.api_records, name="api_records"),
    path("orders/", views.order_list, name="order_list"),
    path("climate/", views.climate, name="climate"),
]
