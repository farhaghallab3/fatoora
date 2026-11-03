from django.urls import path

from .views import CurrentOrganizationView

urlpatterns = [path("", CurrentOrganizationView.as_view(), name="organization")]
