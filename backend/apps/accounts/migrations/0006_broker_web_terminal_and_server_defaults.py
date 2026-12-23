from django.db import migrations, models
from django.db.models import Q


def set_alfa_default_server(apps, schema_editor):
    Broker = apps.get_model("accounts", "Broker")
    BrokerServer = apps.get_model("accounts", "BrokerServer")
    broker = Broker.objects.filter(slug="alfa-forex").first()
    if broker is not None:
        broker.capabilities = {
            **(broker.capabilities or {}),
            "trading": True,
            "pending_order_modification": False,
        }
        broker.save(update_fields=("capabilities",))
        BrokerServer.objects.filter(
            broker=broker,
            name="AlfaForexRU-Real",
        ).update(is_demo=False, is_default=True)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0005_brokerserver"),
    ]

    operations = [
        migrations.AddField(
            model_name="broker",
            name="web_terminal_url",
            field=models.URLField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name="brokerserver",
            name="is_demo",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="brokerserver",
            name="is_default",
            field=models.BooleanField(default=False),
        ),
        migrations.AddConstraint(
            model_name="brokerserver",
            constraint=models.UniqueConstraint(
                condition=Q(is_default=True),
                fields=("broker",),
                name="unique_default_broker_server",
            ),
        ),
        migrations.RunPython(set_alfa_default_server, migrations.RunPython.noop),
    ]
