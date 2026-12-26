from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("advisors", "0003_advisorrun"),
    ]

    operations = [
        migrations.AddField(
            model_name="advisorrun",
            name="restart_requested",
            field=models.BooleanField(default=False),
        ),
    ]
