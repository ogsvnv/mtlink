from rest_framework.authentication import SessionAuthentication


class CsrfEnforcingSessionAuthentication(SessionAuthentication):
    """Сессийная аутентификация с обязательной CSRF-проверкой небезопасных методов.

    Штатная SessionAuthentication проверяет CSRF только для аутентифицированных
    запросов. Для экранов входа и регистрации это недостаточно: сессию браузера
    нужно защищать и до появления пользователя в сессии.
    """

    SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

    def authenticate(self, request):
        if request.method in self.SAFE_METHODS:
            return super().authenticate(request)

        self.enforce_csrf(request)
        user = getattr(request._request, "user", None)
        if user is None or not user.is_active:
            return None
        return (user, None)