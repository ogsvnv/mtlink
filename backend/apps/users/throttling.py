from django.conf import settings

from rest_framework.throttling import SimpleRateThrottle


class AuthAttemptThrottle(SimpleRateThrottle):
    """Ограничение частоты попыток входа и регистрации по IP-адресу."""

    scope = "auth_attempt"

    def get_rate(self):
        return getattr(settings, "AUTH_ATTEMPT_THROTTLE_RATE", "20/min")

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": self.get_ident(request),
        }