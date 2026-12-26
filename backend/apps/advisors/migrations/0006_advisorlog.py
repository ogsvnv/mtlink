import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("advisors", "0005_advisorrun_live_trading_confirmed_at"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AdvisorLog",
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
                ("event_id", models.UUIDField(default=uuid.uuid4, editable=False)),
                ("advisor_name", models.CharField(max_length=120)),
                ("run_name", models.CharField(max_length=120)),
                ("symbol", models.CharField(max_length=64)),
                ("timeframe", models.CharField(max_length=4)),
                ("generation", models.PositiveIntegerField()),
                (
                    "level",
                    models.CharField(
                        choices=[
                            ("debug", "Debug"),
                            ("info", "Info"),
                            ("warning", "Warning"),
                            ("error", "Error"),
                        ],
                        max_length=8,
                    ),
                ),
                ("message", models.CharField(max_length=1000)),
                (
                    "advisor_instance",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="logs",
                        to="advisors.advisorinstance",
                    ),
                ),
                (
                    "run",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="logs",
                        to="advisors.advisorrun",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="advisor_logs",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-created_at", "-id"),
                "indexes": [
                    models.Index(
                        fields=["user", "-created_at"],
                        name="advisor_log_user_time_idx",
                    ),
                    models.Index(
                        fields=["advisor_instance", "-created_at"],
                        name="advisor_log_instance_time_idx",
                    ),
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="advisorlog",
            constraint=models.UniqueConstraint(
                fields=("user", "event_id"),
                name="advisor_log_event_unique",
            ),
        ),
    ]
