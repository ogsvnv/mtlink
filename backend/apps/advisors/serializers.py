import ast

from rest_framework import serializers

from apps.advisors.models import AdvisorScript


MAX_ADVISOR_CODE_SIZE = 256 * 1024
MAX_USER_ADVISOR_STORAGE = 10 * 1024 * 1024
MAX_USER_ADVISOR_SCRIPTS = 100


class AdvisorScriptSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdvisorScript
        fields = (
            "id",
            "name",
            "sha256",
            "size_bytes",
            "created_at",
        )
        read_only_fields = fields


class AdvisorScriptCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    code = serializers.CharField(
        allow_blank=False,
        trim_whitespace=False,
    )

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Укажите название советника.")
        if "\x00" in value:
            raise serializers.ValidationError(
                "Название содержит недопустимый нулевой символ."
            )
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise serializers.ValidationError(
                "Название должно содержать корректный Unicode-текст."
            ) from None
        return value

    def validate_code(self, value):
        try:
            encoded = value.encode("utf-8")
        except UnicodeEncodeError:
            raise serializers.ValidationError(
                "Код должен содержать корректный Unicode-текст."
            ) from None
        if not encoded.strip():
            raise serializers.ValidationError(
                "Код советника не должен быть пустым."
            )
        if len(encoded) > MAX_ADVISOR_CODE_SIZE:
            raise serializers.ValidationError(
                f"Размер кода не должен превышать "
                f"{MAX_ADVISOR_CODE_SIZE // 1024} КиБ."
            )
        if "\x00" in value:
            raise serializers.ValidationError(
                "Код содержит недопустимый нулевой символ."
            )
        try:
            ast.parse(value, filename="<advisor>", mode="exec")
        except (SyntaxError, ValueError, RecursionError) as error:
            raise serializers.ValidationError(
                f"Синтаксическая ошибка Python: {error}"
            ) from None
        return value
