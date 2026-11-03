from rest_framework.routers import DefaultRouter

from django.urls import path

from .views import DashboardStatsView, EGSUnitViewSet, InvoiceViewSet, WebhookEndpointViewSet

router = DefaultRouter(trailing_slash=True)
router.include_root_view = False
router.register("egs-units", EGSUnitViewSet, basename="egs-unit")
router.register("invoices", InvoiceViewSet, basename="invoice")
router.register("webhooks", WebhookEndpointViewSet, basename="webhook")

urlpatterns = [path("dashboard/stats/", DashboardStatsView.as_view(), name="dashboard-stats"), *router.urls]
