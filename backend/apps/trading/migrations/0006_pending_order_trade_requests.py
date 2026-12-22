import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("trading", "0005_accountriskstate_riskprofile_max_daily_loss_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="traderequest",
            name="order",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="trade_requests",
                to="trading.order",
            ),
        ),
        migrations.AddField(
            model_name="traderequest",
            name="side",
            field=models.CharField(
                blank=True,
                choices=[("buy", "Buy"), ("sell", "Sell")],
                max_length=4,
            ),
        ),
        migrations.AddField(
            model_name="traderequest",
            name="order_type",
            field=models.CharField(
                blank=True,
                choices=[
                    ("limit", "Limit"),
                    ("stop", "Stop"),
                    ("stop_limit", "Stop Limit"),
                ],
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="traderequest",
            name="price",
            field=models.DecimalField(
                blank=True,
                decimal_places=10,
                max_digits=24,
                null=True,
            ),
        ),
    ]
