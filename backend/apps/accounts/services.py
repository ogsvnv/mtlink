from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import (
    AccountConnection,
    AccountSnapshot,
    Broker,
    TradingAccount,
)
from apps.market.models import Quote, TradingInstrument
from apps.trading.models import Deal, Order, Position, RiskProfile


DEMO_BROKER_SLUG = "demo"
DEMO_ACCOUNT_NAME = "Demo account"

DEMO_INSTRUMENTS = (
    {
        "symbol": "EURUSD",
        "display_name": "Euro / US Dollar",
        "asset_class": TradingInstrument.AssetClass.FOREX,
        "base_currency": "EUR",
        "quote_currency": "USD",
        "digits": 5,
        "point": Decimal("0.00001"),
        "contract_size": Decimal("100000"),
        "bid": Decimal("1.08421"),
        "ask": Decimal("1.08435"),
    },
    {
        "symbol": "GBPUSD",
        "display_name": "British Pound / US Dollar",
        "asset_class": TradingInstrument.AssetClass.FOREX,
        "base_currency": "GBP",
        "quote_currency": "USD",
        "digits": 5,
        "point": Decimal("0.00001"),
        "contract_size": Decimal("100000"),
        "bid": Decimal("1.27120"),
        "ask": Decimal("1.27138"),
    },
    {
        "symbol": "XAUUSD",
        "display_name": "Gold / US Dollar",
        "asset_class": TradingInstrument.AssetClass.METAL,
        "base_currency": "XAU",
        "quote_currency": "USD",
        "digits": 2,
        "point": Decimal("0.01"),
        "contract_size": Decimal("100"),
        "bid": Decimal("2035.40"),
        "ask": Decimal("2035.75"),
    },
)


@transaction.atomic
def create_demo_account(user):
    broker = Broker.objects.get(slug=DEMO_BROKER_SLUG)
    external_id = f"DEMO-{user.pk.hex[:8].upper()}"

    account, created = TradingAccount.objects.get_or_create(
        user=user,
        broker=broker,
        environment=TradingAccount.Environment.DEMO,
        name=DEMO_ACCOUNT_NAME,
        defaults={
            "external_id": external_id,
            "server": "MT Link Demo",
            "currency": "USD",
            "leverage": 100,
        },
    )

    account = (
        TradingAccount.objects.select_for_update()
        .select_related("broker")
        .get(pk=account.pk)
    )
    broker = account.broker
    now = timezone.now()
    AccountConnection.objects.update_or_create(
        account=account,
        defaults={
            "status": AccountConnection.Status.CONNECTED,
            "last_checked_at": now,
            "last_connected_at": now,
            "last_error_code": "",
        },
    )

    snapshot = account.snapshots.order_by("-observed_at").first()
    snapshot_values = {
        "source": broker.adapter_key,
        "observed_at": now,
        "balance": Decimal("10000.00"),
        "equity": Decimal("10007.67"),
        "margin": Decimal("135.00"),
        "free_margin": Decimal("9872.67"),
        "credit": Decimal("0.00"),
        "currency": "USD",
    }
    if snapshot is None:
        AccountSnapshot.objects.create(account=account, **snapshot_values)
    else:
        snapshot.source = broker.adapter_key
        snapshot.observed_at = now
        snapshot.save(update_fields=("source", "observed_at", "updated_at"))

    instruments = {}
    for item in DEMO_INSTRUMENTS:
        defaults = {
            "display_name": item["display_name"],
            "asset_class": item["asset_class"],
            "base_currency": item["base_currency"],
            "quote_currency": item["quote_currency"],
            "digits": item["digits"],
            "point": item["point"],
            "contract_size": item["contract_size"],
            "min_volume": Decimal("0.01"),
            "max_volume": Decimal("100"),
            "volume_step": Decimal("0.01"),
            "is_active": True,
        }
        instrument, _ = TradingInstrument.objects.update_or_create(
            broker=broker,
            symbol=item["symbol"],
            defaults=defaults,
        )
        instruments[item["symbol"]] = instrument
        quote, quote_created = Quote.objects.get_or_create(
            account=account,
            instrument=instrument,
            defaults={
                "source": broker.adapter_key,
                "bid": item["bid"],
                "ask": item["ask"],
                "observed_at": now,
            },
        )
        if not quote_created:
            quote.source = broker.adapter_key
            quote.observed_at = now
            quote.save(
                update_fields=("source", "observed_at", "updated_at")
            )

    if created:
        eurusd = instruments["EURUSD"]
        gbpusd = instruments["GBPUSD"]
        Position.objects.update_or_create(
            account=account,
            external_id="DEMO-POS-1001",
            defaults={
                "instrument": eurusd,
                "side": Position.Side.BUY,
                "volume": Decimal("0.10"),
                "open_price": Decimal("1.08250"),
                "stop_loss": Decimal("1.07800"),
                "take_profit": Decimal("1.09000"),
                "profit": Decimal("12.50"),
                "swap": Decimal("-0.10"),
                "commission": Decimal("-0.35"),
                "opened_at": now,
                "status": Position.Status.OPEN,
            },
        )
        Position.objects.update_or_create(
            account=account,
            external_id="DEMO-POS-1002",
            defaults={
                "instrument": gbpusd,
                "side": Position.Side.SELL,
                "volume": Decimal("0.05"),
                "open_price": Decimal("1.27300"),
                "stop_loss": Decimal("1.27800"),
                "take_profit": Decimal("1.26500"),
                "profit": Decimal("-4.20"),
                "swap": Decimal("0.00"),
                "commission": Decimal("-0.18"),
                "opened_at": now,
                "status": Position.Status.OPEN,
            },
        )

        Order.objects.update_or_create(
            account=account,
            external_id="DEMO-ORD-2001",
            defaults={
                "instrument": eurusd,
                "side": Order.Side.BUY,
                "order_type": Order.OrderType.LIMIT,
                "status": Order.Status.PENDING,
                "volume": Decimal("0.10"),
                "price": Decimal("1.08000"),
                "stop_loss": None,
                "take_profit": Decimal("1.09000"),
                "created_at_broker": now,
            },
        )

        Deal.objects.update_or_create(
            account=account,
            external_id="DEMO-DEAL-3001",
            defaults={
                "instrument": eurusd,
                "external_order_id": "DEMO-ORD-1999",
                "external_position_id": "DEMO-POS-0999",
                "side": Deal.Side.BUY,
                "entry_type": Deal.EntryType.OUT,
                "volume": Decimal("0.10"),
                "price": Decimal("1.08300"),
                "profit": Decimal("25.00"),
                "commission": Decimal("-0.35"),
                "swap": Decimal("-0.15"),
                "executed_at": now,
            },
        )
        Deal.objects.update_or_create(
            account=account,
            external_id="DEMO-DEAL-3002",
            defaults={
                "instrument": gbpusd,
                "external_order_id": "DEMO-ORD-1998",
                "external_position_id": "DEMO-POS-0998",
                "side": Deal.Side.SELL,
                "entry_type": Deal.EntryType.OUT,
                "volume": Decimal("0.05"),
                "price": Decimal("1.27000"),
                "profit": Decimal("10.50"),
                "commission": Decimal("-0.18"),
                "swap": Decimal("0.00"),
                "executed_at": now,
            },
        )

    RiskProfile.objects.get_or_create(
        account=account,
        defaults={
            "trading_enabled": (
                account.environment == TradingAccount.Environment.DEMO
            )
        },
    )

    return account, created
