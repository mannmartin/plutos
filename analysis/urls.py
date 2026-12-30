from django.urls import path

from . import views

app_name = "analysis"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("forecast/", views.forecast, name="forecast"),
    path("import/", views.import_statements, name="import"),
]
