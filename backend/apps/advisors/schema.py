from decimal import Decimal, InvalidOperation

from rest_framework import serializers


MAX_ADVISOR_PARAMETERS = 50
MAX_PARAMETER_CHOICES = 50
PARAMETER_TYPES = {"integer", "number", "string", "boolean", "choice"}

_COMMON_FIELDS = {"type", "default", "label", "description"}
_NUMERIC_FIELDS = {"minimum", "maximum", "step"}
_STRING_FIELDS = {"min_length", "max_length"}


def _is_finite_number(value):
    if type(value) not in (int, float):
        return False
    if type(value) is int:
        return True
    return Decimal(str(value)).is_finite()


def _is_on_step(value, definition):
    if "step" not in definition:
        return True
    try:
        origin = Decimal(str(definition.get("minimum", 0)))
        step = Decimal(str(definition["step"]))
        offset = (Decimal(str(value)) - origin) / step
    except (InvalidOperation, ZeroDivisionError):
        return False
    return offset == offset.to_integral_value()


def _validate_parameter_value(name, definition, value):
    parameter_type = definition["type"]
    type_checks = {
        "integer": lambda item: type(item) is int,
        "number": _is_finite_number,
        "string": lambda item: isinstance(item, str),
        "boolean": lambda item: type(item) is bool,
        "choice": lambda item: (
            isinstance(item, str) and item in definition["choices"]
        ),
    }
    if not type_checks[parameter_type](value):
        raise serializers.ValidationError(
            f"Параметр {name}: значение не соответствует типу {parameter_type}."
        )

    if parameter_type in {"integer", "number"}:
        if (
            "minimum" in definition and value < definition["minimum"]
        ) or (
            "maximum" in definition and value > definition["maximum"]
        ):
            raise serializers.ValidationError(
                f"Параметр {name}: значение выходит за допустимые границы."
            )
        if not _is_on_step(value, definition):
            raise serializers.ValidationError(
                f"Параметр {name}: значение не соответствует шагу "
                f"{definition['step']}."
            )
    elif parameter_type == "string":
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise serializers.ValidationError(
                f"Параметр {name}: строка содержит некорректный Unicode."
            ) from None
        if "\x00" in value:
            raise serializers.ValidationError(
                f"Параметр {name}: строка содержит недопустимый нулевой символ."
            )
        if (
            "min_length" in definition and len(value) < definition["min_length"]
        ) or (
            "max_length" in definition and len(value) > definition["max_length"]
        ):
            raise serializers.ValidationError(
                f"Параметр {name}: длина строки не соответствует ограничениям."
            )


def validate_parameter_schema(parameter_schema):
    if not isinstance(parameter_schema, dict):
        raise serializers.ValidationError(
            "PARAMETER_SCHEMA должен быть словарём описаний параметров."
        )
    if len(parameter_schema) > MAX_ADVISOR_PARAMETERS:
        raise serializers.ValidationError(
            f"PARAMETER_SCHEMA не может содержать более "
            f"{MAX_ADVISOR_PARAMETERS} параметров."
        )

    for name, definition in parameter_schema.items():
        if (
            not isinstance(name, str)
            or not name.isidentifier()
            or name.startswith("_")
        ):
            raise serializers.ValidationError(
                "Имена параметров должны быть публичными идентификаторами Python."
            )
        if not isinstance(definition, dict):
            raise serializers.ValidationError(
                f"PARAMETER_SCHEMA: описание параметра {name} должно быть словарём."
            )

        parameter_type = definition.get("type")
        if not isinstance(parameter_type, str) or parameter_type not in PARAMETER_TYPES:
            raise serializers.ValidationError(
                f"Параметр {name}: неподдерживаемый type."
            )
        if "default" not in definition:
            raise serializers.ValidationError(
                f"Параметр {name}: поле default обязательно."
            )

        allowed_fields = set(_COMMON_FIELDS)
        if parameter_type in {"integer", "number"}:
            allowed_fields |= _NUMERIC_FIELDS
        elif parameter_type == "string":
            allowed_fields |= _STRING_FIELDS
        elif parameter_type == "choice":
            allowed_fields.add("choices")

        if any(not isinstance(field, str) for field in definition):
            raise serializers.ValidationError(
                f"Параметр {name}: имена полей должны быть строками."
            )
        unknown_fields = set(definition) - allowed_fields
        if unknown_fields:
            raise serializers.ValidationError(
                f"Параметр {name}: неизвестные поля "
                f"{', '.join(sorted(unknown_fields))}."
            )

        label = definition.get("label", name)
        description = definition.get("description", "")
        if not isinstance(label, str) or not label.strip() or len(label) > 80:
            raise serializers.ValidationError(
                f"Параметр {name}: label должен быть строкой длиной до 80 символов."
            )
        if not isinstance(description, str) or len(description) > 500:
            raise serializers.ValidationError(
                f"Параметр {name}: description должен быть строкой до 500 символов."
            )
        for field, value in (("label", label), ("description", description)):
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                raise serializers.ValidationError(
                    f"Параметр {name}: {field} содержит некорректный Unicode."
                ) from None
            if "\x00" in value:
                raise serializers.ValidationError(
                    f"Параметр {name}: {field} содержит недопустимый символ."
                )

        if parameter_type in {"integer", "number"}:
            for field in ("minimum", "maximum", "step"):
                if field not in definition:
                    continue
                value = definition[field]
                is_valid = (
                    type(value) is int
                    if parameter_type == "integer"
                    else _is_finite_number(value)
                )
                if not is_valid:
                    raise serializers.ValidationError(
                        f"Параметр {name}: {field} имеет неверный тип."
                    )
            if "step" in definition and definition["step"] <= 0:
                raise serializers.ValidationError(
                    f"Параметр {name}: step должен быть положительным."
                )
            if (
                "minimum" in definition
                and "maximum" in definition
                and definition["minimum"] > definition["maximum"]
            ):
                raise serializers.ValidationError(
                    f"Параметр {name}: minimum не может превышать maximum."
                )
        elif parameter_type == "string":
            for field in ("min_length", "max_length"):
                if field not in definition:
                    continue
                value = definition[field]
                if type(value) is not int or not 0 <= value <= 4000:
                    raise serializers.ValidationError(
                        f"Параметр {name}: {field} должен быть целым числом "
                        "от 0 до 4000."
                    )
            if (
                "min_length" in definition
                and "max_length" in definition
                and definition["min_length"] > definition["max_length"]
            ):
                raise serializers.ValidationError(
                    f"Параметр {name}: min_length не может превышать max_length."
                )
        elif parameter_type == "choice":
            choices = definition.get("choices")
            if (
                not isinstance(choices, list)
                or not choices
                or len(choices) > MAX_PARAMETER_CHOICES
                or any(
                    not isinstance(choice, str)
                    or not choice
                    or len(choice) > 120
                    for choice in choices
                )
                or len(set(choices)) != len(choices)
            ):
                raise serializers.ValidationError(
                    f"Параметр {name}: choices должен содержать от 1 до "
                    f"{MAX_PARAMETER_CHOICES} уникальных строк."
                )
            for choice in choices:
                try:
                    choice.encode("utf-8")
                except UnicodeEncodeError:
                    raise serializers.ValidationError(
                        f"Параметр {name}: вариант выбора содержит "
                        "некорректный Unicode."
                    ) from None
                if "\x00" in choice:
                    raise serializers.ValidationError(
                        f"Параметр {name}: вариант выбора содержит "
                        "недопустимый символ."
                    )

        _validate_parameter_value(name, definition, definition["default"])


def validate_parameter_values(parameter_schema, values, current=None):
    if not isinstance(values, dict):
        raise serializers.ValidationError(
            "parameters должен быть объектом с именованными значениями."
        )

    unknown_keys = set(values) - set(parameter_schema)
    if unknown_keys:
        raise serializers.ValidationError(
            "Неизвестные параметры: " + ", ".join(sorted(unknown_keys)) + "."
        )

    current = current or {}
    normalized = {}
    for name, definition in parameter_schema.items():
        value = values.get(name, current.get(name, definition["default"]))
        _validate_parameter_value(name, definition, value)
        normalized[name] = value
    return normalized
