"""Master URL Configuration for MECH Django Project."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("marketplace.urls")),
]
