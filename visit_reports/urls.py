from django.contrib.auth import views as auth_views
from django.urls import path

from . import api, views

app_name = "visit_reports"

urlpatterns = [
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", views.visit_list, name="visit_list"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("visits/new/", views.visit_new, name="visit_new"),
    path("visits/<str:visit_id>/", views.visit_detail, name="visit_detail"),
    path("visits/<str:visit_id>/generate/", views.generate, name="generate"),
    path("doctors/", views.doctor_list, name="doctor_list"),
    path("doctors/new/", views.doctor_new, name="doctor_new"),
    path("notes/extract/", views.note_source_extract, name="note_source_extract"),
    path("notes/attachments/<int:pk>/", views.attachment_file, name="attachment_file"),
    path("notes/attachments/<int:pk>/discard/", views.note_source_discard, name="note_source_discard"),
    path("reports/<int:pk>/", views.report_detail, name="report_detail"),
    # REST API
    path("api/visits/<str:visit_id>/reports/", api.visit_reports, name="api_visit_reports"),
    path("api/reports/<int:pk>/", api.report_detail, name="api_report_detail"),
]
