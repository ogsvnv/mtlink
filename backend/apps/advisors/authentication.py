import secrets

from django.conf import settings
from rest_framework.authentication import (
    BaseAuthentication,
    get_authorization_header,
)
from rest_framework.exceptions import AuthenticationFailed


class StrategyRunnerPrincipal:
    is_authenticated = True
    is_anonymous = False
    is_active = True
    username = "strategy-runner"


class StrategyRunnerAuthentication(BaseAuthentication):
    def authenticate(self, request):
        expected_token = settings.STRATEGY_RUNNER_TOKEN
        if not expected_token:
            raise AuthenticationFailed("Strategy Runner API is disabled.")

        parts = get_authorization_header(request).split()
        if len(parts) != 2 or parts[0].lower() != b"bearer":
            raise AuthenticationFailed("A valid runner bearer token is required.")

        try:
            provided_token = parts[1].decode("utf-8")
        except UnicodeDecodeError:
            raise AuthenticationFailed("Invalid runner bearer token.") from None

        if not secrets.compare_digest(provided_token, expected_token):
            raise AuthenticationFailed("Invalid runner bearer token.")

        return StrategyRunnerPrincipal(), None

    def authenticate_header(self, request):
        return "Bearer"
