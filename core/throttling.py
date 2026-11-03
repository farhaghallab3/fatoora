"""Throttles for the unauthenticated auth endpoints (brute force on login, mass sign-ups).

Rates are read from settings on every request (AUTH_THROTTLE_RATE / REGISTER_THROTTLE_RATE, "N/period"), so they can
be tuned from the environment and overridden in tests. The client is identified by IP; behind nginx set
REST_FRAMEWORK["NUM_PROXIES"] (prod does) so the real client address is used, not nginx's.
"""
from django.conf import settings
from rest_framework.throttling import SimpleRateThrottle


class _IPThrottle(SimpleRateThrottle):
    rate_setting = ""

    def get_rate(self):
        return getattr(settings, self.rate_setting)

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class AuthRateThrottle(_IPThrottle):
    """Login and token refresh."""

    scope = "auth"
    rate_setting = "AUTH_THROTTLE_RATE"


class RegisterRateThrottle(_IPThrottle):
    scope = "register"
    rate_setting = "REGISTER_THROTTLE_RATE"
