from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0007_instrument_group_path_quote_prices"),
    ]

    operations = [
        migrations.AddField(
            model_name="tradinginstrument",
            name="tick_size",
            field=models.DecimalField(
                blank=True,
                decimal_places=10,
                default=None,
                max_digits=20,
                null=True,
            ),
        ),
    ]
