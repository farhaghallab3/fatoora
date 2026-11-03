from django.urls import path
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from core.throttling import AuthRateThrottle

from .views import MeView, RegisterView


class ThrottledLoginView(TokenObtainPairView):
    throttle_classes = [AuthRateThrottle]


class ThrottledRefreshView(TokenRefreshView):
    throttle_classes = [AuthRateThrottle]


LoginView = extend_schema_view(post=extend_schema(tags=["auth"]))(ThrottledLoginView)
RefreshView = extend_schema_view(post=extend_schema(tags=["auth"]))(ThrottledRefreshView)

urlpatterns = [
    path("register/", RegisterView.as_view(), name="auth-register"),
    path("login/", LoginView.as_view(), name="auth-login"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("refresh/", RefreshView.as_view(), name="auth-refresh"),
]
