from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("trading", "0007_alter_traderequest_operation"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="rejection_reason",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
    ]
