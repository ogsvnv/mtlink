from django.db import migrations


def create_demo_broker(apps, schema_editor):
    Broker = apps.get_model("accounts", "Broker")
    Broker.objects.get_or_create(
        slug="demo",
        defaults={
            "name": "MT Link Demo",
            "description": (
                "Демонстрационный источник данных MT Link."
            ),
            "adapter_key": "demo-gateway",
            "capabilities": {
                "account_info": True,
                "instruments": True,
                "quotes": True,
                "positions": True,
                "orders": True,
                "deal_history": True,
                "trading": False,
            },
            "is_active": True,
        },
    )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            create_demo_broker,
            migrations.RunPython.noop,
        ),
    ]
