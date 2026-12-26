import ast
from collections.abc import Mapping

from rest_framework import serializers

from apps.advisors.models import AdvisorInstance, AdvisorScript
from apps.advisors.schema import (
    validate_parameter_schema,
    validate_parameter_values,
)


MAX_ADVISOR_CODE_SIZE = 256 * 1024
MAX_USER_ADVISOR_STORAGE = 10 * 1024 * 1024
MAX_USER_ADVISOR_SCRIPTS = 100
SUPPORTED_SDK_VERSION = "0.1"
REQUIRED_METADATA = {"SDK_VERSION", "NAME", "VERSION", "PARAMETER_SCHEMA"}


def _assignment_name(node):
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target = node.targets[0]
        return target.id if isinstance(target, ast.Name) else None
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id
    return None


def validate_advisor_source(code):
    try:
        encoded = code.encode("utf-8")
    except UnicodeEncodeError:
        raise serializers.ValidationError(
            "Код должен содержать корректный Unicode-текст."
        ) from None

    if not encoded.strip():
        raise serializers.ValidationError("Код советника не должен быть пустым.")
    if len(encoded) > MAX_ADVISOR_CODE_SIZE:
        raise serializers.ValidationError(
            f"Размер кода не должен превышать "
            f"{MAX_ADVISOR_CODE_SIZE // 1024} КиБ."
        )
    if "\x00" in code:
        raise serializers.ValidationError(
            "Код содержит недопустимый нулевой символ."
        )

    try:
        tree = ast.parse(code, filename="<advisor>", mode="exec")
    except (SyntaxError, ValueError, RecursionError) as error:
        raise serializers.ValidationError(
            f"Синтаксическая ошибка Python: {error}"
        ) from None

    metadata = {}
    for node in tree.body:
        name = _assignment_name(node)
        if name not in REQUIRED_METADATA | {"VERSION"}:
            continue
        if name in metadata:
            raise serializers.ValidationError(
                f"Метаданные {name} должны быть объявлены один раз."
            )
        try:
            metadata[name] = ast.literal_eval(node.value)
        except (ValueError, TypeError, RecursionError):
            raise serializers.ValidationError(
                f"Метаданные {name} должны быть статическим литералом."
            ) from None

    missing = REQUIRED_METADATA - metadata.keys()
    if missing:
        raise serializers.ValidationError(
            "Не найдены обязательные метаданные: "
            + ", ".join(sorted(missing))
            + "."
        )

    sdk_version = metadata["SDK_VERSION"]
    if sdk_version != SUPPORTED_SDK_VERSION:
        raise serializers.ValidationError(
            f"Неподдерживаемая версия MT Link SDK: {sdk_version!r}. "
            f"Требуется {SUPPORTED_SDK_VERSION}."
        )

    name = metadata["NAME"]
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise serializers.ValidationError(
            "NAME должен быть непустой строкой длиной до 120 символов."
        )
    if "\x00" in name:
        raise serializers.ValidationError("NAME содержит недопустимый символ.")

    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        raise serializers.ValidationError(
            "NAME должен содержать корректный Unicode-текст."
        ) from None

    parameter_schema = metadata["PARAMETER_SCHEMA"]
    validate_parameter_schema(parameter_schema)

    version = metadata["VERSION"]
    if not isinstance(version, str) or not version.strip() or len(version) > 32:
        raise serializers.ValidationError(
            "VERSION должен быть непустой строкой длиной до 32 символов."
        )

    if "\x00" in version:
        raise serializers.ValidationError("VERSION содержит недопустимый символ.")
    try:
        version.encode("utf-8")
    except UnicodeEncodeError:
        raise serializers.ValidationError(
            "VERSION должен содержать корректный Unicode-текст."
        ) from None

    advisor_classes = [
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "Advisor"
    ]
    if len(advisor_classes) != 1:
        raise serializers.ValidationError(
            "Советник должен содержать ровно один класс Advisor."
        )

    methods = {
        node.name: node
        for node in advisor_classes[0].body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    if "__init__" not in methods:
        raise serializers.ValidationError(
            "Класс Advisor должен реализовывать __init__."
        )
    on_bar = methods.get("on_bar")
    if on_bar is None:
        raise serializers.ValidationError(
            "Класс Advisor должен реализовывать on_bar(close)."
        )
    positional_args = on_bar.args.posonlyargs + on_bar.args.args
    if [argument.arg for argument in positional_args[:2]] != ["self", "close"]:
        raise serializers.ValidationError(
            "Сигнатура on_bar должна начинаться с self, close."
        )

    return {
        "name": name.strip(),
        "version": version.strip(),
        "sdk_version": sdk_version,
        "parameter_schema": parameter_schema,
    }


class AdvisorScriptSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdvisorScript
        fields = (
            "id",
            "name",
            "version",
            "sha256",
            "size_bytes",
            "parameter_schema",
            "created_at",
        )
        read_only_fields = fields


class AdvisorScriptCreateSerializer(serializers.Serializer):
    code = serializers.CharField(
        allow_blank=False,
        trim_whitespace=False,
    )

    def validate_code(self, value):
        self.context["advisor_metadata"] = validate_advisor_source(value)
        return value

    def validate(self, attrs):
        attrs.update(self.context["advisor_metadata"])
        return attrs


class AdvisorInstanceSerializer(serializers.ModelSerializer):
    advisor_script_id = serializers.UUIDField(read_only=True)
    advisor_name = serializers.CharField(
        source="advisor_script.name",
        read_only=True,
    )
    advisor_version = serializers.CharField(
        source="advisor_script.version",
        read_only=True,
    )
    parameter_schema = serializers.JSONField(
        source="advisor_script.parameter_schema",
        read_only=True,
    )

    class Meta:
        model = AdvisorInstance
        fields = (
            "id",
            "name",
            "advisor_script_id",
            "advisor_name",
            "advisor_version",
            "parameters",
            "parameter_schema",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class AdvisorInstanceCreateSerializer(serializers.Serializer):
    advisor_script_id = serializers.PrimaryKeyRelatedField(
        source="advisor_script",
        queryset=AdvisorScript.objects.none(),
    )
    name = serializers.CharField(max_length=120, required=False)
    parameters = serializers.JSONField(required=False, default=dict)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["advisor_script_id"].queryset = AdvisorScript.objects.filter(
            user=self.context["request"].user
        )

    def validate(self, attrs):
        script = attrs["advisor_script"]
        name = attrs.get("name", script.name).strip()
        if not name:
            raise serializers.ValidationError(
                {"name": "Имя экземпляра не должно быть пустым."}
            )
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            raise serializers.ValidationError(
                {"name": "Имя содержит некорректный Unicode."}
            ) from None
        if "\x00" in name:
            raise serializers.ValidationError(
                {"name": "Имя содержит недопустимый нулевой символ."}
            )

        attrs["name"] = name
        attrs["parameters"] = validate_parameter_values(
            script.parameter_schema,
            attrs.get("parameters", {}),
        )
        return attrs


class AdvisorInstanceUpdateSerializer(serializers.ModelSerializer):
    name = serializers.CharField(max_length=120, required=False)
    parameters = serializers.JSONField(required=False)

    class Meta:
        model = AdvisorInstance
        fields = ("name", "parameters")

    def to_internal_value(self, data):
        if not isinstance(data, Mapping):
            raise serializers.ValidationError("Ожидается JSON-объект.")
        unknown_fields = set(data) - {"name", "parameters"}
        if unknown_fields:
            raise serializers.ValidationError(
                {
                    "advisor_script_id": (
                        "Версия исходника экземпляра неизменяема. "
                        "Изменять разрешено только name и parameters."
                    )
                }
            )
        return super().to_internal_value(data)

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError(
                "Имя экземпляра не должно быть пустым."
            )
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise serializers.ValidationError(
                "Имя содержит некорректный Unicode."
            ) from None
        if "\x00" in value:
            raise serializers.ValidationError(
                "Имя содержит недопустимый нулевой символ."
            )
        return value

    def validate(self, attrs):
        if "parameters" in attrs:
            attrs["parameters"] = validate_parameter_values(
                self.instance.advisor_script.parameter_schema,
                attrs["parameters"],
                current=self.instance.parameters,
            )
        return attrs
