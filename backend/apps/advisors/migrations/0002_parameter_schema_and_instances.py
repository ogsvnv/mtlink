import ast
import math
import uuid
from decimal import Decimal, InvalidOperation

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def _extract_schema(source):
    try:
        tree = ast.parse(source, mode="exec")
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name)
                and target.id == "PARAMETER_SCHEMA"
                for target in node.targets
            ):
                schema = ast.literal_eval(node.value)
                break
            if (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == "PARAMETER_SCHEMA"
            ):
                schema = ast.literal_eval(node.value)
                break
        else:
            return {}

        if not isinstance(schema, dict) or len(schema) > 50:
            return {}
        for name, definition in schema.items():
            if (
                not isinstance(name, str)
                or not name.isidentifier()
                or name.startswith("_")
                or not isinstance(definition, dict)
            ):
                return {}

            parameter_type = definition.get("type")
            if not isinstance(parameter_type, str) or parameter_type not in {
                "integer", "number", "string", "boolean", "choice"
            }:
                return {}
            if "default" not in definition:
                return {}

            default = definition["default"]
            if parameter_type == "integer":
                if type(default) is not int:
                    return {}
            elif parameter_type == "number":
                if (
                    type(default) not in (int, float)
                    or (type(default) is float and not math.isfinite(default))
                ):
                    return {}
            elif parameter_type == "string":
                if not isinstance(default, str) or "\x00" in default:
                    return {}
            elif parameter_type == "boolean":
                if type(default) is not bool:
                    return {}
            else:
                choices = definition.get("choices")
                if (
                    not isinstance(choices, list)
                    or not choices
                    or len(choices) > 50
                    or any(
                        not isinstance(item, str) or not item or len(item) > 120
                        for item in choices
                    )
                    or len(set(choices)) != len(choices)
                    or default not in choices
                ):
                    return {}

            try:
                default.encode("utf-8") if isinstance(default, str) else None
            except UnicodeEncodeError:
                return {}

            common = {"type", "default", "label", "description"}
            optional = (
                {"minimum", "maximum", "step"}
                if parameter_type in {"integer", "number"}
                else {"min_length", "max_length"}
                if parameter_type == "string"
                else {"choices"}
                if parameter_type == "choice"
                else set()
            )
            if set(definition) - common - optional:
                return {}
            label = definition.get("label", name)
            description = definition.get("description", "")
            if (
                not isinstance(label, str)
                or not label.strip()
                or len(label) > 80
                or not isinstance(description, str)
                or len(description) > 500
            ):
                return {}
            metadata_texts = [label, description]
            if parameter_type == "choice":
                metadata_texts.extend(choices)
            for text in metadata_texts:
                if "\x00" in text:
                    return {}
                try:
                    text.encode("utf-8")
                except UnicodeEncodeError:
                    return {}

            if parameter_type in {"integer", "number"}:
                for field in ("minimum", "maximum", "step"):
                    value = definition.get(field)
                    if field not in definition:
                        continue
                    if parameter_type == "integer":
                        if type(value) is not int:
                            return {}
                    elif (
                        type(value) not in (int, float)
                        or (type(value) is float and not math.isfinite(value))
                    ):
                        return {}
                if "step" in definition:
                    if definition["step"] <= 0:
                        return {}
                    try:
                        origin = Decimal(str(definition.get("minimum", 0)))
                        step = Decimal(str(definition["step"]))
                        offset = (Decimal(str(default)) - origin) / step
                    except (InvalidOperation, ZeroDivisionError):
                        return {}
                    if offset != offset.to_integral_value():
                        return {}
                if (
                    "minimum" in definition
                    and "maximum" in definition
                    and definition["minimum"] > definition["maximum"]
                ):
                    return {}
                if (
                    "minimum" in definition and default < definition["minimum"]
                ) or (
                    "maximum" in definition and default > definition["maximum"]
                ):
                    return {}
            elif parameter_type == "string":
                for field in ("min_length", "max_length"):
                    value = definition.get(field)
                    if field in definition and (
                        type(value) is not int or not 0 <= value <= 4000
                    ):
                        return {}
                if (
                    "min_length" in definition
                    and "max_length" in definition
                    and definition["min_length"] > definition["max_length"]
                ):
                    return {}
                if (
                    "min_length" in definition and len(default) < definition["min_length"]
                ) or (
                    "max_length" in definition and len(default) > definition["max_length"]
                ):
                    return {}
        return schema
    except (SyntaxError, ValueError, TypeError, RecursionError):
        return {}


def backfill_parameter_schemas(apps, schema_editor):
    AdvisorScript = apps.get_model("advisors", "AdvisorScript")
    database = schema_editor.connection.alias
    scripts = AdvisorScript.objects.using(database).only("pk", "code")
    for script in scripts.iterator():
        AdvisorScript.objects.using(database).filter(pk=script.pk).update(
            parameter_schema=_extract_schema(script.code)
        )


class Migration(migrations.Migration):
    dependencies = [
        ("advisors", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="advisorscript",
            name="parameter_schema",
            field=models.JSONField(default=dict),
        ),
        migrations.RunPython(
            backfill_parameter_schemas,
            migrations.RunPython.noop,
        ),
        migrations.CreateModel(
            name="AdvisorInstance",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("name", models.CharField(max_length=120)),
                ("parameters", models.JSONField(default=dict)),
                (
                    "advisor_script",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="instances",
                        to="advisors.advisorscript",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="advisor_instances",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-updated_at", "-created_at"),
            },
        ),
    ]
