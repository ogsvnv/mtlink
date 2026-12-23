from django.db import migrations, models
from django.db.models import F, Q


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0006_seed_alfa_forex_symbol_rule"),
    ]

    operations = [
        migrations.AddField(
            model_name="tradinginstrument",
            name="group_path",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddConstraint(
            model_name="quote",
            constraint=models.CheckConstraint(
                condition=Q(bid__gt=0),
                name="quote_bid_gt_zero",
            ),
        ),
        migrations.AddConstraint(
            model_name="quote",
            constraint=models.CheckConstraint(
                condition=Q(ask__gt=0),
                name="quote_ask_gt_zero",
            ),
        ),
    ]
