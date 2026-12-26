from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("advisors", "0004_advisorrun_restart_requested"),
    ]

    operations = [
        migrations.AddField(
            model_name="advisorrun",
            name="live_trading_confirmed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
