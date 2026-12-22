from django.db import models
from django.db.models import F, Q

from apps.accounts.models import TradingAccount
from apps.core.models import UUIDTimeStampedModel


class TradingInstrument(UUIDTimeStampedModel):
    class AssetClass(models.TextChoices):
        FOREX = "forex", "Forex"
        METAL = "metal", "Metal"
        INDEX = "index", "Index"
        STOCK = "stock", "Stock"
        CRYPTO = "crypto", "Crypto"
        OTHER = "other", "Other"

    broker = models.ForeignKey(
        "accounts.Broker",
        on_delete=models.PROTECT,
        related_name="instruments",
    )
    symbol = models.CharField(max_length=32)
    display_name = models.CharField(max_length=120)
    asset_class = models.CharField(
        max_length=16,
        choices=AssetClass.choices,
        default=AssetClass.OTHER,
    )
    base_currency = models.CharField(max_length=8, blank=True)
    quote_currency = models.CharField(max_length=8, blank=True)
    digits = models.PositiveSmallIntegerField(default=5)
    point = models.DecimalField(max_digits=20, decimal_places=10)
    contract_size = models.DecimalField(max_digits=20, decimal_places=8)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("symbol",)
        constraints = [
            models.UniqueConstraint(
                fields=("broker", "symbol"),
                name="unique_broker_instrument_symbol",
            ),
        ]

    def __str__(self):
        return f"{self.broker.slug}:{self.symbol}"


class Quote(UUIDTimeStampedModel):
    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="quotes",
    )
    instrument = models.ForeignKey(
        TradingInstrument,
        on_delete=models.CASCADE,
        related_name="quotes",
    )
    source = models.CharField(max_length=64)
    bid = models.DecimalField(max_digits=24, decimal_places=10)
    ask = models.DecimalField(max_digits=24, decimal_places=10)
    observed_at = models.DateTimeField()

    class Meta:
        ordering = ("instrument__symbol",)
        constraints = [
            models.UniqueConstraint(
                fields=("account", "instrument"),
                name="unique_account_instrument_quote",
            ),
            models.CheckConstraint(
                condition=Q(ask__gte=F("bid")),
                name="quote_ask_gte_bid",
            ),
        ]
        indexes = [
            models.Index(fields=("account", "observed_at")),
        ]

    def __str__(self):
        return f"{self.instrument.symbol} {self.bid}/{self.ask}"
