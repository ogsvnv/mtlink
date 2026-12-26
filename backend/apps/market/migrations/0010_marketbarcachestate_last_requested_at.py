from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0009_market_bar_cache"),
    ]

    operations = [
        migrations.AddField(
            model_name="marketbarcachestate",
            name="last_requested_at",
            field=models.DateTimeField(
                blank=True,
                db_index=True,
                null=True,
            ),
        ),
    ]
