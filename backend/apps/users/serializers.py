from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.users.models import UserPreference


User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        # is_staff нужен frontend, чтобы показывать ссылку на Django Admin
        # только администраторам; выдать права через этот API нельзя.
        fields = ("id", "username", "date_joined", "is_staff")
        read_only_fields = fields


class RegistrationSerializer(serializers.Serializer):
    username = serializers.CharField(
        max_length=150,
        trim_whitespace=False,
        validators=[UnicodeUsernameValidator()],
    )
    password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )

    def validate_username(self, value):
        value = value.strip()
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError(
                "A user with this username already exists."
            )
        return value

    def validate(self, attrs):
        # Кандидат пользователя нужен UserAttributeSimilarityValidator:
        # без него пароль, совпадающий с username, не отклоняется.
        candidate = User(username=attrs["username"])
        try:
            validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as error:
            raise serializers.ValidationError(
                {"password": list(error.messages)}
            ) from None
        return attrs


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=False)
    password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )


class UserPreferencesSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserPreference
        fields = (
            "default_timeframe",
            "default_chart_type",
            "show_market_watch",
        )
