import uuid

import django.db.models.deletion
from django.db import migrations, models


def seed_alfa_forex_broker(apps, schema_editor):
    Broker = apps.get_model("accounts", "Broker")
    Broker.objects.update_or_create(
        slug="alfa-forex",
        defaults={
            "name": "Alfa Forex",
            "description": "MT5 Web Terminal read-only adapter.",
            "adapter_key": "mt5",
            "capabilities": {
                "account_info": True,
                "instruments": True,
                "quotes": True,
                "historical_data": True,
                "synthetic_data": False,
                "positions": True,
                "orders": True,
                "deal_history": True,
                "trading": False,
            },
            "is_active": True,
        },
    )


def remove_alfa_forex_broker(apps, schema_editor):
    Broker = apps.get_model("accounts", "Broker")
    Broker.objects.filter(slug="alfa-forex", adapter_key="mt5").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_enable_demo_trading"),
    ]

    operations = [
        migrations.CreateModel(
            name="AccountCredential",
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
                ("password_encrypted", models.TextField()),
                (
                    "account",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="credentials",
                        to="accounts.tradingaccount",
                    ),
                ),
            ],
        ),
        migrations.AlterField(
            model_name="accountsnapshot",
            name="free_margin",
            field=models.DecimalField(
                blank=True,
                decimal_places=8,
                max_digits=24,
                null=True,
            ),
        ),
        migrations.RunPython(
            seed_alfa_forex_broker,
            remove_alfa_forex_broker,
        ),
    ]
