from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("trading", "0012_alter_traderequest_status_placed"),
    ]

    operations = [
        migrations.AddField(
            model_name="traderequest",
            name="comment",
            field=models.CharField(blank=True, max_length=31),
        ),
    ]
