from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("trading", "0010_order_created_at_nullable"),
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
                    ("failed", "Failed"),
                    ("unknown", "Execution Outcome Unknown"),
                ],
                default="pending",
                max_length=20,
            ),
        ),
    ]
