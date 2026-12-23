from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("trading", "0013_traderequest_comment"),
    ]

    operations = [
        migrations.AlterField(
            model_name="position",
            name="status",
            field=models.CharField(
                choices=[
                    ("open", "Open"),
                    ("closed", "Closed"),
                    ("unknown", "Unconfirmed"),
                ],
                default="open",
                max_length=8,
            ),
        ),
    ]
