from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0003_instrument_spec_nullable"),
    ]

    operations = [
        migrations.AlterField(
            model_name="tradinginstrument",
            name="min_volume",
            field=models.DecimalField(
                blank=True,
                decimal_places=8,
                default=None,
                max_digits=20,
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="tradinginstrument",
            name="max_volume",
            field=models.DecimalField(
                blank=True,
                decimal_places=8,
                default=None,
                max_digits=20,
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="tradinginstrument",
            name="volume_step",
            field=models.DecimalField(
                blank=True,
                decimal_places=8,
                default=None,
                max_digits=20,
                null=True,
            ),
        ),
    ]
