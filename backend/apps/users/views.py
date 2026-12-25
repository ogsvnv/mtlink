from django.contrib.auth import authenticate, get_user_model, login, logout
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.authentication import CsrfEnforcingSessionAuthentication
from apps.users.models import UserPreference
from apps.users.serializers import (
    LoginSerializer,
    RegistrationSerializer,
    UserPreferencesSerializer,
    UserSerializer,
)
from apps.users.throttling import AuthAttemptThrottle


User = get_user_model()

INVALID_CREDENTIALS_DETAIL = "Invalid credentials."


class RegisterView(APIView):
    authentication_classes = (CsrfEnforcingSessionAuthentication,)
    permission_classes = ()
    throttle_classes = (AuthAttemptThrottle,)

    def post(self, request):
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Регистрация создаёт только обычного пользователя: административные
        # права назначаются исключительно через Django Admin.
        user = User.objects.create_user(
            username=serializer.validated_data["username"],
            password=serializer.validated_data["password"],
        )
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    authentication_classes = (CsrfEnforcingSessionAuthentication,)
    permission_classes = ()
    throttle_classes = (AuthAttemptThrottle,)

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(
            request,
            username=serializer.validated_data["username"],
            password=serializer.validated_data["password"],
        )
        if user is None or not user.is_active:
            # Нейтральный ответ не раскрывает существование учётной записи.
            return Response(
                {"detail": INVALID_CREDENTIALS_DETAIL},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        login(request, user)
        return Response(UserSerializer(user).data)


class LogoutView(APIView):
    authentication_classes = (CsrfEnforcingSessionAuthentication,)

    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CurrentUserView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class UserPreferencesView(APIView):
    def get(self, request):
        preferences, _ = UserPreference.objects.get_or_create(user=request.user)
        return Response(UserPreferencesSerializer(preferences).data)

    def patch(self, request):
        preferences, _ = UserPreference.objects.get_or_create(user=request.user)
        serializer = UserPreferencesSerializer(
            preferences,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
