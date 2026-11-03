from rest_framework.routers import DefaultRouter

from .views import APIKeyViewSet

router = DefaultRouter(trailing_slash=True)
router.include_root_view = False
router.register("api-keys", APIKeyViewSet, basename="api-key")

urlpatterns = router.urls
