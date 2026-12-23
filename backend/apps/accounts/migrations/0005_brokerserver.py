import uuid

import django.db.models.deletion
from django.db import migrations, models


def seed_alfa_forex_server(apps, schema_editor):
    Broker = apps.get_model("accounts", "Broker")
    BrokerServer = apps.get_model("accounts", "BrokerServer")
    broker = Broker.objects.filter(slug="alfa-forex").first()
    if broker is None:
        return
    BrokerServer.objects.update_or_create(
        broker=broker,
        name="AlfaForexRU-Real",
        defaults={
            "ws_host": "trade.alfaforex.ru",
            "tls_server_name": "trade.alfaforex.ru",
            "server_time_offset_seconds": 10800,
            "is_active": True,
        },
    )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0004_mt5_credentials_and_alfa_forex"),
    ]

    operations = [
        migrations.CreateModel(
            name="BrokerServer",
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
                ("name", models.CharField(max_length=128)),
                ("ws_host", models.CharField(blank=True, max_length=255)),
                ("tls_server_name", models.CharField(blank=True, max_length=255)),
                ("server_time_offset_seconds", models.IntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                (
                    "broker",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="servers",
                        to="accounts.broker",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("broker", "name"),
                        name="unique_broker_server_name",
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(("server_time_offset_seconds__gte", -50400))
                            & models.Q(("server_time_offset_seconds__lte", 50400))
                        ),
                        name="broker_server_time_offset_bounds",
                    ),
                ],
            },
        ),
        migrations.RunPython(seed_alfa_forex_server, migrations.RunPython.noop),
    ]
