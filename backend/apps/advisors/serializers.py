from pathlib import Path

from rest_framework import serializers

from apps.advisors.models import AdvisorFile


MAX_ADVISOR_FILE_SIZE = 256 * 1024
ALLOWED_ADVISOR_EXTENSIONS = {".py", ".adv"}


class AdvisorFileSerializer(serializers.ModelSerializer):
    filename = serializers.SerializerMethodField()

    def get_filename(self, obj):
        return Path(obj.file.name).name

    class Meta:
        model = AdvisorFile
        fields = (
            "id",
            "name",
            "filename",
            "sha256",
            "size_bytes",
            "created_at",
        )
        read_only_fields = fields


class AdvisorFileUploadSerializer(serializers.Serializer):
    file = serializers.FileField()
    name = serializers.CharField(max_length=120, required=False, allow_blank=True)

    def validate_file(self, value):
        if value.size == 0:
            raise serializers.ValidationError("Файл не должен быть пустым.")
        if value.size > MAX_ADVISOR_FILE_SIZE:
            raise serializers.ValidationError(
                f"Размер файла не должен превышать "
                f"{MAX_ADVISOR_FILE_SIZE // 1024} КиБ."
            )
        if Path(value.name).suffix.lower() not in ALLOWED_ADVISOR_EXTENSIONS:
            raise serializers.ValidationError(
                "Допускаются только файлы .py и .adv."
            )

        content = value.read()
        try:
            source = content.decode("utf-8")
        except UnicodeDecodeError:
            raise serializers.ValidationError(
                "Файл должен быть текстом в кодировке UTF-8."
            ) from None
        if "\x00" in source:
            raise serializers.ValidationError("Файл содержит недопустимые данные.")
        value.seek(0)
        return value
