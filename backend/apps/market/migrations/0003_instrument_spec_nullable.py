from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0002_tradinginstrument_max_volume_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="tradinginstrument",
            name="point",
            field=models.DecimalField(
                blank=True,
                decimal_places=10,
                max_digits=20,
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="tradinginstrument",
            name="contract_size",
            field=models.DecimalField(
                blank=True,
                decimal_places=8,
                max_digits=20,
                null=True,
            ),
        ),
    ]
