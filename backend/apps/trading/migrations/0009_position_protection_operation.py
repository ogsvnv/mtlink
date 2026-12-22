from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("trading", "0008_order_rejection_reason"),
    ]

    operations = [
        migrations.AlterField(
            model_name="traderequest",
            name="operation",
            field=models.CharField(
                choices=[
                    ("market_buy", "Market Buy"),
                    ("market_sell", "Market Sell"),
                    ("close_position", "Close Position"),
                    ("place_pending_order", "Place Pending Order"),
                    ("modify_pending_order", "Modify Pending Order"),
                    ("cancel_pending_order", "Cancel Pending Order"),
                    (
                        "modify_position_protection",
                        "Modify Position Protection",
                    ),
                ],
                max_length=32,
            ),
        ),
    ]
