from django.urls import include, path

urlpatterns = [
    path("auth/", include("accounts.urls")),
    path("organization/", include("tenants.urls")),
    path("", include("einvoicing.urls")),
    path("", include("api_keys.urls")),
    path("billing/", include("billing.urls")),
]
