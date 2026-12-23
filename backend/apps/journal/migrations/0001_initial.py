import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("accounts", "0007_account_terminal_preference"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="JournalEvent",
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
                ("occurred_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "level",
                    models.CharField(
                        choices=[
                            ("debug", "Debug"),
                            ("info", "Info"),
                            ("warning", "Warning"),
                            ("error", "Error"),
                            ("critical", "Critical"),
                        ],
                        max_length=10,
                    ),
                ),
                (
                    "subsystem",
                    models.CharField(
                        choices=[
                            ("system", "System"),
                            ("network", "Network"),
                            ("trade", "Trade"),
                            ("gateway", "Gateway"),
                            ("advisor", "Advisor"),
                        ],
                        max_length=10,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("mtlink", "MT Link"),
                            ("mt5_adapter", "MT5 Adapter"),
                            ("advisor", "Advisor"),
                            ("external", "External"),
                        ],
                        default="mtlink",
                        max_length=16,
                    ),
                ),
                ("source_event_id", models.CharField(blank=True, default="", max_length=128)),
                ("source_payload_hash", models.CharField(blank=True, default="", max_length=64)),
                ("source_ref", models.CharField(blank=True, default="", max_length=128)),
                ("code", models.CharField(max_length=100)),
                ("message", models.CharField(max_length=2000)),
                ("correlation_id", models.CharField(blank=True, default="", max_length=128)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "account",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="journal_events",
                        to="accounts.tradingaccount",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="journal_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-occurred_at", "-id"),
                "indexes": [
                    models.Index(
                        fields=["user", "-occurred_at"],
                        name="journal_user_time_idx",
                    ),
                    models.Index(
                        fields=["account", "-occurred_at"],
                        name="journal_acct_time_idx",
                    ),
                    models.Index(
                        fields=["account", "subsystem", "-occurred_at"],
                        name="journal_acct_sub_time_idx",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        condition=~models.Q(source_event_id=""),
                        fields=("user", "source", "source_event_id"),
                        name="journal_source_event_unique",
                    ),
                ],
            },
        ),
    ]
