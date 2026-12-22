from django.db import migrations


def enable_demo_trading(apps, schema_editor):
    Broker = apps.get_model("accounts", "Broker")
    broker = Broker.objects.filter(slug="demo").first()
    if broker is None:
        return

    capabilities = dict(broker.capabilities or {})
    capabilities.update(
        {
            "historical_data": True,
            "synthetic_data": True,
            "trading": True,
        }
    )
    broker.capabilities = capabilities
    broker.save(update_fields=("capabilities",))


def disable_demo_trading(apps, schema_editor):
    Broker = apps.get_model("accounts", "Broker")
    broker = Broker.objects.filter(slug="demo").first()
    if broker is None:
        return

    capabilities = dict(broker.capabilities or {})
    capabilities["trading"] = False
    broker.capabilities = capabilities
    broker.save(update_fields=("capabilities",))


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_seed_demo_broker"),
    ]

    operations = [
        migrations.RunPython(enable_demo_trading, disable_demo_trading),
    ]
