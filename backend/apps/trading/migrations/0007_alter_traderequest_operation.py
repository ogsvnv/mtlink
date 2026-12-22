from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("trading", "0006_pending_order_trade_requests"),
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
                ],
                max_length=24,
            ),
        ),
    ]
