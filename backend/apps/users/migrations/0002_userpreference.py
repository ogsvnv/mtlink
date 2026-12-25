import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="UserPreference",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "default_timeframe",
                    models.CharField(
                        choices=[
                            ("M1", "M1"),
                            ("M5", "M5"),
                            ("M15", "M15"),
                            ("M30", "M30"),
                            ("H1", "H1"),
                            ("H4", "H4"),
                            ("D1", "D1"),
                        ],
                        default="M5",
                        max_length=3,
                    ),
                ),
                (
                    "default_chart_type",
                    models.CharField(
                        choices=[
                            ("candles", "Candles"),
                            ("line", "Line"),
                            ("bars", "Bars"),
                        ],
                        default="candles",
                        max_length=10,
                    ),
                ),
                (
                    "show_market_watch",
                    models.BooleanField(default=True),
                ),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="preferences",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
    ]
