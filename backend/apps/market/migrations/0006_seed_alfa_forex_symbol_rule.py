from django.db import migrations


def seed_alfa_forex_suffix_rule(apps, schema_editor):
    Broker = apps.get_model("accounts", "Broker")
    BrokerSymbolRule = apps.get_model("market", "BrokerSymbolRule")
    TradingInstrument = apps.get_model("market", "TradingInstrument")

    broker = Broker.objects.filter(slug="alfa-forex").first()
    if broker is None:
        return

    BrokerSymbolRule.objects.get_or_create(
        broker=broker,
        prefix="",
        suffix="rfd",
        defaults={"priority": 100, "is_active": True},
    )

    batch = []
    instruments = TradingInstrument.objects.filter(
        broker=broker,
        symbol__iendswith="rfd",
    ).iterator()
    for instrument in instruments:
        instrument.canonical_symbol = instrument.symbol[:-3].upper()
        batch.append(instrument)
        if len(batch) == 500:
            TradingInstrument.objects.bulk_update(
                batch, ("canonical_symbol",)
            )
            batch.clear()

    if batch:
        TradingInstrument.objects.bulk_update(
            batch, ("canonical_symbol",)
        )


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0005_brokersymbolmapping_brokersymbolrule_and_more"),
    ]

    operations = [
        migrations.RunPython(
            seed_alfa_forex_suffix_rule,
            migrations.RunPython.noop,
        ),
    ]
