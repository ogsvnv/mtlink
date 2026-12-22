from django.db import models
from django.db.models import Q

from apps.accounts.models import TradingAccount
from apps.core.models import UUIDTimeStampedModel
from apps.market.models import TradingInstrument


class Position(UUIDTimeStampedModel):
    class Side(models.TextChoices):
        BUY = "buy", "Buy"
        SELL = "sell", "Sell"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="positions",
    )
    instrument = models.ForeignKey(
        TradingInstrument,
        on_delete=models.PROTECT,
        related_name="positions",
    )
    external_id = models.CharField(max_length=128)
    side = models.CharField(max_length=4, choices=Side.choices)
    status = models.CharField(
        max_length=8,
        choices=Status.choices,
        default=Status.OPEN,
    )
    volume = models.DecimalField(max_digits=20, decimal_places=8)
    open_price = models.DecimalField(max_digits=24, decimal_places=10)
    stop_loss = models.DecimalField(
        max_digits=24,
        decimal_places=10,
        null=True,
        blank=True,
    )
    take_profit = models.DecimalField(
        max_digits=24,
        decimal_places=10,
        null=True,
        blank=True,
    )
    profit = models.DecimalField(max_digits=24, decimal_places=8, default=0)
    swap = models.DecimalField(max_digits=24, decimal_places=8, default=0)
    commission = models.DecimalField(max_digits=24, decimal_places=8, default=0)
    opened_at = models.DateTimeField()

    class Meta:
        ordering = ("-opened_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("account", "external_id"),
                name="unique_account_position_external_id",
            ),
            models.CheckConstraint(
                condition=Q(volume__gt=0),
                name="position_volume_gt_zero",
            ),
        ]

    def __str__(self):
        return f"{self.external_id} {self.instrument.symbol}"


class Order(UUIDTimeStampedModel):
    class Side(models.TextChoices):
        BUY = "buy", "Buy"
        SELL = "sell", "Sell"

    class OrderType(models.TextChoices):
        LIMIT = "limit", "Limit"
        STOP = "stop", "Stop"
        STOP_LIMIT = "stop_limit", "Stop Limit"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        TRIGGERED = "triggered", "Triggered"
        CANCELLED = "cancelled", "Cancelled"
        REJECTED = "rejected", "Rejected"

    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="orders",
    )
    instrument = models.ForeignKey(
        TradingInstrument,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    external_id = models.CharField(max_length=128)
    side = models.CharField(max_length=4, choices=Side.choices)
    order_type = models.CharField(max_length=16, choices=OrderType.choices)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
    )
    volume = models.DecimalField(max_digits=20, decimal_places=8)
    price = models.DecimalField(max_digits=24, decimal_places=10)
    stop_loss = models.DecimalField(
        max_digits=24,
        decimal_places=10,
        null=True,
        blank=True,
    )
    take_profit = models.DecimalField(
        max_digits=24,
        decimal_places=10,
        null=True,
        blank=True,
    )
    created_at_broker = models.DateTimeField()

    class Meta:
        ordering = ("-created_at_broker",)
        constraints = [
            models.UniqueConstraint(
                fields=("account", "external_id"),
                name="unique_account_order_external_id",
            ),
            models.CheckConstraint(
                condition=Q(volume__gt=0),
                name="order_volume_gt_zero",
            ),
        ]

    def __str__(self):
        return f"{self.external_id} {self.instrument.symbol}"


class Deal(UUIDTimeStampedModel):
    class Side(models.TextChoices):
        BUY = "buy", "Buy"
        SELL = "sell", "Sell"

    class EntryType(models.TextChoices):
        IN = "in", "Entry"
        OUT = "out", "Exit"
        INOUT = "inout", "Reverse"

    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="deals",
    )
    instrument = models.ForeignKey(
        TradingInstrument,
        on_delete=models.PROTECT,
        related_name="deals",
    )
    external_id = models.CharField(max_length=128)
    external_order_id = models.CharField(max_length=128, blank=True)
    external_position_id = models.CharField(max_length=128, blank=True)
    side = models.CharField(max_length=4, choices=Side.choices)
    entry_type = models.CharField(max_length=8, choices=EntryType.choices)
    volume = models.DecimalField(max_digits=20, decimal_places=8)
    price = models.DecimalField(max_digits=24, decimal_places=10)
    profit = models.DecimalField(max_digits=24, decimal_places=8, default=0)
    commission = models.DecimalField(max_digits=24, decimal_places=8, default=0)
    swap = models.DecimalField(max_digits=24, decimal_places=8, default=0)
    executed_at = models.DateTimeField()

    class Meta:
        ordering = ("-executed_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("account", "external_id"),
                name="unique_account_deal_external_id",
            ),
            models.CheckConstraint(
                condition=Q(volume__gt=0),
                name="deal_volume_gt_zero",
            ),
        ]

    def __str__(self):
        return f"{self.external_id} {self.instrument.symbol}"
