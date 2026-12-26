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
    canonical_symbol = models.CharField(max_length=32, blank=True)
    display_name = models.CharField(max_length=120)
    group_path = models.CharField(max_length=255, blank=True)
    asset_class = models.CharField(
        max_length=16,
        choices=AssetClass.choices,
        default=AssetClass.OTHER,
    )
    base_currency = models.CharField(max_length=8, blank=True)
    quote_currency = models.CharField(max_length=8, blank=True)
    digits = models.PositiveSmallIntegerField(default=5)
    point = models.DecimalField(
        max_digits=20,
        decimal_places=10,
        null=True,
        blank=True,
    )
    tick_size = models.DecimalField(
        max_digits=20,
        decimal_places=10,
        null=True,
        blank=True,
        default=None,
    )
    contract_size = models.DecimalField(
        max_digits=20,
        decimal_places=8,
        null=True,
        blank=True,
    )
    min_volume = models.DecimalField(
        max_digits=20,
        decimal_places=8,
        null=True,
        blank=True,
        default=None,
    )
    max_volume = models.DecimalField(
        max_digits=20,
        decimal_places=8,
        null=True,
        blank=True,
        default=None,
    )
    volume_step = models.DecimalField(
        max_digits=20,
        decimal_places=8,
        null=True,
        blank=True,
        default=None,
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("symbol",)
        constraints = [
            models.UniqueConstraint(
                fields=("broker", "symbol"),
                name="unique_broker_instrument_symbol",
            ),
            models.CheckConstraint(
                condition=Q(min_volume__gt=0),
                name="instrument_min_volume_gt_zero",
            ),
            models.CheckConstraint(
                condition=Q(max_volume__gte=F("min_volume")),
                name="instrument_max_volume_gte_min",
            ),
            models.CheckConstraint(
                condition=Q(volume_step__gt=0),
                name="instrument_volume_step_gt_zero",
            ),
        ]
        indexes = [models.Index(fields=("broker", "canonical_symbol"))]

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
                condition=Q(bid__gt=0),
                name="quote_bid_gt_zero",
            ),
            models.CheckConstraint(
                condition=Q(ask__gt=0),
                name="quote_ask_gt_zero",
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

class BrokerSymbolMapping(UUIDTimeStampedModel):
    broker = models.ForeignKey(
        "accounts.Broker",
        on_delete=models.CASCADE,
        related_name="symbol_mappings",
    )
    broker_symbol = models.CharField(max_length=32)
    canonical_symbol = models.CharField(max_length=32)

    class Meta:
        ordering = ("broker_symbol",)
        constraints = [
            models.UniqueConstraint(
                fields=("broker", "broker_symbol"),
                name="unique_broker_symbol_mapping",
            ),
        ]

    def __str__(self):
        return f"{self.broker.slug}:{self.broker_symbol} -> {self.canonical_symbol}"


class BrokerSymbolRule(UUIDTimeStampedModel):
    broker = models.ForeignKey(
        "accounts.Broker",
        on_delete=models.CASCADE,
        related_name="symbol_rules",
    )
    prefix = models.CharField(max_length=32, blank=True)
    suffix = models.CharField(max_length=32, blank=True)
    priority = models.PositiveSmallIntegerField(default=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("priority", "id")
        constraints = [
            models.UniqueConstraint(
                fields=("broker", "prefix", "suffix"),
                name="unique_broker_symbol_rule",
            ),
            models.CheckConstraint(
                condition=Q(prefix__gt="") | Q(suffix__gt=""),
                name="broker_symbol_rule_not_empty",
            ),
        ]

    def __str__(self):
        return f"{self.broker.slug}: {self.prefix}...{self.suffix}"


class MarketDataFeed(UUIDTimeStampedModel):
    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="market_data_feeds",
    )
    identity = models.CharField(max_length=64)
    broker_slug = models.CharField(max_length=64)
    adapter_key = models.CharField(max_length=64)
    server = models.CharField(max_length=128, blank=True)
    environment = models.CharField(max_length=8)
    server_config = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("account", "identity"),
                name="unique_account_market_data_feed",
            ),
        ]

    def __str__(self):
        return (
            f"{self.broker_slug}:{self.server or 'default'} "
            f"({self.environment})"
        )


class MarketBar(UUIDTimeStampedModel):
    class VolumeType(models.TextChoices):
        TICK = "tick", "Tick volume"
        REAL = "real", "Real volume"
        SYNTHETIC = "synthetic", "Synthetic volume"
        UNKNOWN = "unknown", "Unknown"

    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="market_bars",
    )
    instrument = models.ForeignKey(
        TradingInstrument,
        on_delete=models.CASCADE,
        related_name="market_bars",
    )
    feed = models.ForeignKey(
        MarketDataFeed,
        on_delete=models.CASCADE,
        related_name="bars",
    )
    timeframe = models.CharField(max_length=4)
    time = models.DateTimeField()
    open = models.DecimalField(max_digits=24, decimal_places=10)
    high = models.DecimalField(max_digits=24, decimal_places=10)
    low = models.DecimalField(max_digits=24, decimal_places=10)
    close = models.DecimalField(max_digits=24, decimal_places=10)
    volume = models.DecimalField(max_digits=24, decimal_places=8)
    volume_type = models.CharField(
        max_length=16,
        choices=VolumeType.choices,
        default=VolumeType.UNKNOWN,
    )
    source = models.CharField(max_length=64)
    synthetic = models.BooleanField(default=False)
    is_complete = models.BooleanField(default=True)

    class Meta:
        ordering = ("time",)
        constraints = [
            models.UniqueConstraint(
                fields=("account", "feed", "instrument", "timeframe", "time"),
                name="unique_account_feed_market_bar",
            ),
            models.CheckConstraint(
                condition=Q(high__gte=F("low")),
                name="market_bar_high_gte_low",
            ),
            models.CheckConstraint(
                condition=Q(low__lte=F("open")) & Q(low__lte=F("close")),
                name="market_bar_low_lte_prices",
            ),
            models.CheckConstraint(
                condition=Q(high__gte=F("open")) & Q(high__gte=F("close")),
                name="market_bar_high_gte_prices",
            ),
            models.CheckConstraint(
                condition=Q(volume__gte=0),
                name="market_bar_volume_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.instrument.symbol} {self.timeframe} @ {self.time}"


class MarketBarCacheState(UUIDTimeStampedModel):
    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="market_bar_cache_states",
    )
    instrument = models.ForeignKey(
        TradingInstrument,
        on_delete=models.CASCADE,
        related_name="market_bar_cache_states",
    )
    feed = models.ForeignKey(
        MarketDataFeed,
        on_delete=models.CASCADE,
        related_name="cache_states",
    )
    timeframe = models.CharField(max_length=4)
    coverage_start = models.DateTimeField()
    coverage_end = models.DateTimeField()
    refreshed_at = models.DateTimeField()
    last_requested_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
    )
    source = models.CharField(max_length=64)
    synthetic = models.BooleanField(default=False)

    class Meta:
        ordering = ("-refreshed_at",)
        indexes = [
            models.Index(
                fields=(
                    "account",
                    "feed",
                    "instrument",
                    "timeframe",
                    "coverage_start",
                    "coverage_end",
                ),
                name="market_bar_cache_range_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=(
                    "account",
                    "feed",
                    "instrument",
                    "timeframe",
                    "coverage_start",
                    "coverage_end",
                ),
                name="unique_market_bar_cache_range",
            ),
            models.CheckConstraint(
                condition=Q(coverage_end__gte=F("coverage_start")),
                name="market_bar_cache_valid_range",
            ),
        ]

    def __str__(self):
        return f"{self.instrument.symbol} {self.timeframe} cache"
