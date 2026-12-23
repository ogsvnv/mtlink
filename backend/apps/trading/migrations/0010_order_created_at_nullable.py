from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("trading", "0009_position_protection_operation"),
    ]

    operations = [
        migrations.AlterField(
            model_name="order",
            name="created_at_broker",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
