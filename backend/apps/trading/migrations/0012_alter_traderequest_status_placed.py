from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("trading", "0011_alter_traderequest_status"),
    ]

    operations = [
        migrations.AlterField(
            model_name="traderequest",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("risk_rejected", "Risk Rejected"),
                    ("filled", "Filled"),
                    ("partially_filled", "Partially Filled"),
                    ("placed", "Placed"),
                    ("failed", "Failed"),
                    ("unknown", "Execution Outcome Unknown"),
                ],
                default="pending",
                max_length=20,
            ),
        ),
    ]
