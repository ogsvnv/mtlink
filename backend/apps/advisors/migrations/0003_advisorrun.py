import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0007_account_terminal_preference"),
        ("advisors", "0002_parameter_schema_and_instances"),
        ("market", "0009_market_bar_cache"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AdvisorRun",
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
                ("timeframe", models.CharField(max_length=4)),
                ("parameters", models.JSONField(default=dict)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("created", "Created"),
                            ("queued", "Queued"),
                            ("starting", "Starting"),
                            ("running", "Running"),
                            ("stopping", "Stopping"),
                            ("stopped", "Stopped"),
                            ("failed", "Failed"),
                        ],
                        default="created",
                        max_length=12,
                    ),
                ),
                (
                    "desired_state",
                    models.CharField(
                        choices=[
                            ("running", "Running"),
                            ("stopped", "Stopped"),
                        ],
                        default="stopped",
                        max_length=8,
                    ),
                ),
                ("generation", models.PositiveIntegerField(default=0)),
                ("worker_id", models.CharField(blank=True, max_length=128)),
                ("lease_expires_at", models.DateTimeField(blank=True, null=True)),
                ("heartbeat_at", models.DateTimeField(blank=True, null=True)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("stopped_at", models.DateTimeField(blank=True, null=True)),
                ("last_error_code", models.CharField(blank=True, max_length=64)),
                ("last_error_message", models.CharField(blank=True, max_length=255)),
                (
                    "account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="advisor_runs",
                        to="accounts.tradingaccount",
                    ),
                ),
                (
                    "advisor_instance",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="runs",
                        to="advisors.advisorinstance",
                    ),
                ),
                (
                    "feed",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="advisor_runs",
                        to="market.marketdatafeed",
                    ),
                ),
                (
                    "instrument",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="advisor_runs",
                        to="market.tradinginstrument",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="advisor_runs",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-created_at",),
                "indexes": [
                    models.Index(
                        fields=["status", "lease_expires_at"],
                        name="advisor_run_lease_idx",
                    ),
                    models.Index(
                        fields=["user", "-created_at"],
                        name="advisor_run_user_created_idx",
                    ),
                    models.Index(
                        fields=["worker_id", "status"],
                        name="advisor_run_worker_idx",
                    ),
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="advisorrun",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    status__in=("queued", "starting", "running", "stopping")
                ),
                fields=("advisor_instance", "account", "instrument", "timeframe"),
                name="unique_active_advisor_run",
            ),
        ),
    ]
