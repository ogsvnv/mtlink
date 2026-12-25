from django.urls import path

from apps.users.views import (
    CurrentUserView,
    LoginView,
    UserPreferencesView,
    LogoutView,
    RegisterView,
)

urlpatterns = [
    path("auth/register/", RegisterView.as_view(), name="auth-register"),
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("auth/me/", CurrentUserView.as_view(), name="auth-me"),
    path(
        "auth/preferences/",
        UserPreferencesView.as_view(),
        name="auth-preferences",
    ),
]