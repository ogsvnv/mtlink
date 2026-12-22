from django.db import migrations


def seed_account_risk_profiles(apps, schema_editor):
    TradingAccount = apps.get_model("accounts", "TradingAccount")
    RiskProfile = apps.get_model("trading", "RiskProfile")

    for account in TradingAccount.objects.only("pk", "environment").iterator():
        RiskProfile.objects.get_or_create(
            account_id=account.pk,
            defaults={
                "trading_enabled": account.environment == "demo",
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_enable_demo_trading"),
        ("trading", "0003_alter_riskprofile_trading_enabled"),
    ]

    operations = [
        migrations.RunPython(
            seed_account_risk_profiles,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
