import uuid

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0007_account_terminal_preference"),
        ("market", "0008_tradinginstrument_tick_size"),
    ]

    operations = [
        migrations.CreateModel(
            name="MarketBar",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("timeframe", models.CharField(max_length=4)),
                ("time", models.DateTimeField()),
                ("open", models.DecimalField(decimal_places=10, max_digits=24)),
                ("high", models.DecimalField(decimal_places=10, max_digits=24)),
                ("low", models.DecimalField(decimal_places=10, max_digits=24)),
                ("close", models.DecimalField(decimal_places=10, max_digits=24)),
                ("volume", models.DecimalField(decimal_places=8, max_digits=24)),
                ("volume_type", models.CharField(
                    choices=[
                        ("tick", "Tick volume"),
                        ("real", "Real volume"),
                        ("synthetic", "Synthetic volume"),
                        ("unknown", "Unknown"),
                    ],
                    default="unknown",
                    max_length=16,
                )),
                ("source", models.CharField(max_length=64)),
                ("synthetic", models.BooleanField(default=False)),
                ("is_complete", models.BooleanField(default=True)),
                ("account", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="market_bars",
                    to="accounts.tradingaccount",
                )),
                ("instrument", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="market_bars",
                    to="market.tradinginstrument",
                )),
            ],
            options={"ordering": ("time",)},
        ),
        migrations.AddConstraint(
            model_name="marketbar",
            constraint=models.UniqueConstraint(
                fields=("account", "instrument", "timeframe", "time"),
                name="unique_account_market_bar",
            ),
        ),
        migrations.AddConstraint(
            model_name="marketbar",
            constraint=models.CheckConstraint(
                condition=models.Q(("high__gte", models.F("low"))),
                name="market_bar_high_gte_low",
            ),
        ),
        migrations.AddConstraint(
            model_name="marketbar",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("low__lte", models.F("open")))
                    & models.Q(("low__lte", models.F("close")))
                ),
                name="market_bar_low_lte_prices",
            ),
        ),
        migrations.AddConstraint(
            model_name="marketbar",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("high__gte", models.F("open")))
                    & models.Q(("high__gte", models.F("close")))
                ),
                name="market_bar_high_lte_prices",
            ),
        ),
        migrations.AddConstraint(
            model_name="marketbar",
            constraint=models.CheckConstraint(
                condition=models.Q(("volume__gte", 0)),
                name="market_bar_volume_nonnegative",
            ),
        ),
        migrations.CreateModel(
            name="MarketBarCacheState",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("timeframe", models.CharField(max_length=4)),
                ("coverage_start", models.DateTimeField()),
                ("coverage_end", models.DateTimeField()),
                ("refreshed_at", models.DateTimeField()),
                ("source", models.CharField(max_length=64)),
                ("synthetic", models.BooleanField(default=False)),
                ("account", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="market_bar_cache_states",
                    to="accounts.tradingaccount",
                )),
                ("instrument", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="market_bar_cache_states",
                    to="market.tradinginstrument",
                )),
            ],
        ),
        migrations.AddConstraint(
            model_name="marketbarcachestate",
            constraint=models.UniqueConstraint(
                fields=("account", "instrument", "timeframe"),
                name="unique_market_bar_cache_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="marketbarcachestate",
            constraint=models.CheckConstraint(
                condition=models.Q(("coverage_end__gte", models.F("coverage_start"))),
                name="market_bar_cache_valid_range",
            ),
        ),
    ]
