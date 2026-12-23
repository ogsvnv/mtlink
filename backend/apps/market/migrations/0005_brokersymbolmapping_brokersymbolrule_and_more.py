import uuid

import django.db.models.deletion
from django.db import migrations, models


def backfill_canonical_symbols(apps, schema_editor):
    TradingInstrument = apps.get_model("market", "TradingInstrument")
    TradingInstrument.objects.update(canonical_symbol=models.F("symbol"))


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0005_brokerserver"),
        ("market", "0004_optional_volume_constraints"),
    ]

    operations = [
        migrations.CreateModel(
            name="BrokerSymbolMapping",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("broker_symbol", models.CharField(max_length=32)),
                ("canonical_symbol", models.CharField(max_length=32)),
                (
                    "broker",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="symbol_mappings",
                        to="accounts.broker",
                    ),
                ),
            ],
            options={
                "ordering": ("broker_symbol",),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("broker", "broker_symbol"),
                        name="unique_broker_symbol_mapping",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="BrokerSymbolRule",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("prefix", models.CharField(blank=True, max_length=32)),
                ("suffix", models.CharField(blank=True, max_length=32)),
                ("priority", models.PositiveSmallIntegerField(default=100)),
                ("is_active", models.BooleanField(default=True)),
                (
                    "broker",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="symbol_rules",
                        to="accounts.broker",
                    ),
                ),
            ],
            options={
                "ordering": ("priority", "id"),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("broker", "prefix", "suffix"),
                        name="unique_broker_symbol_rule",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("prefix__gt", ""), ("suffix__gt", ""), _connector="OR"),
                        name="broker_symbol_rule_not_empty",
                    ),
                ],
            },
        ),
        migrations.AddField(
            model_name="tradinginstrument",
            name="canonical_symbol",
            field=models.CharField(blank=True, max_length=32),
        ),
        migrations.RunPython(backfill_canonical_symbols, migrations.RunPython.noop),
        migrations.AddIndex(
            model_name="tradinginstrument",
            index=models.Index(fields=["broker", "canonical_symbol"], name="market_trad_broker__6c32be_idx"),
        ),
    ]
