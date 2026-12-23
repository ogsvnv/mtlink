from django.conf import settings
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
        UNKNOWN = "unknown", "Unconfirmed"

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
    created_at_broker = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=255, blank=True, default="")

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


class RiskProfile(UUIDTimeStampedModel):
    account = models.OneToOneField(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="risk_profile",
    )
    trading_enabled = models.BooleanField(default=False)
    is_halted = models.BooleanField(default=False)
    halt_reason = models.CharField(max_length=255, blank=True)
    halted_at = models.DateTimeField(null=True, blank=True)
    max_order_volume = models.DecimalField(
        max_digits=20,
        decimal_places=8,
        default=1,
    )
    max_open_positions = models.PositiveSmallIntegerField(default=10)
    max_spread_points = models.PositiveIntegerField(default=50)
    max_quote_age_seconds = models.PositiveIntegerField(default=300)
    allowed_symbols = models.JSONField(default=list, blank=True)
    max_daily_loss = models.DecimalField(
        max_digits=24,
        decimal_places=8,
        default=0,
    )
    max_drawdown_percent = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        default=0,
    )
    require_stop_loss = models.BooleanField(default=False)
    require_take_profit = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(max_order_volume__gt=0),
                name="risk_profile_max_volume_gt_zero",
            ),
            models.CheckConstraint(
                condition=Q(max_open_positions__gt=0),
                name="risk_profile_max_positions_gt_zero",
            ),
            models.CheckConstraint(
                condition=Q(max_daily_loss__gte=0),
                name="risk_profile_daily_loss_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(
                    max_drawdown_percent__gte=0,
                    max_drawdown_percent__lte=100,
                ),
                name="risk_profile_drawdown_percent_range",
            ),
        ]

    def __str__(self):
        return f"Risk profile: {self.account}"


class AccountRiskState(UUIDTimeStampedModel):
    account = models.OneToOneField(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="risk_state",
    )
    trading_date = models.DateField()
    day_start_equity = models.DecimalField(max_digits=24, decimal_places=8)
    equity_peak = models.DecimalField(max_digits=24, decimal_places=8)

    def __str__(self):
        return f"Risk state: {self.account}"


class TradeRequest(UUIDTimeStampedModel):
    class Operation(models.TextChoices):
        MARKET_BUY = "market_buy", "Market Buy"
        MARKET_SELL = "market_sell", "Market Sell"
        CLOSE_POSITION = "close_position", "Close Position"
        PLACE_PENDING_ORDER = "place_pending_order", "Place Pending Order"
        MODIFY_PENDING_ORDER = "modify_pending_order", "Modify Pending Order"
        CANCEL_PENDING_ORDER = "cancel_pending_order", "Cancel Pending Order"
        MODIFY_POSITION_PROTECTION = (
            "modify_position_protection",
            "Modify Position Protection",
        )

    class Source(models.TextChoices):
        MANUAL = "manual", "Manual"
        STRATEGY = "strategy", "Strategy"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RISK_REJECTED = "risk_rejected", "Risk Rejected"
        FILLED = "filled", "Filled"
        PARTIALLY_FILLED = "partially_filled", "Partially Filled"
        PLACED = "placed", "Placed"
        FAILED = "failed", "Failed"
        UNKNOWN = "unknown", "Execution Outcome Unknown"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="trade_requests",
    )
    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="trade_requests",
    )
    instrument = models.ForeignKey(
        TradingInstrument,
        on_delete=models.PROTECT,
        related_name="trade_requests",
        null=True,
        blank=True,
    )
    position = models.ForeignKey(
        Position,
        on_delete=models.SET_NULL,
        related_name="close_requests",
        null=True,
        blank=True,
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.SET_NULL,
        related_name="trade_requests",
        null=True,
        blank=True,
    )
    operation = models.CharField(max_length=32, choices=Operation.choices)
    source = models.CharField(
        max_length=12,
        choices=Source.choices,
        default=Source.MANUAL,
    )
    comment = models.CharField(max_length=31, blank=True)
    side = models.CharField(max_length=4, choices=Order.Side.choices, blank=True)
    order_type = models.CharField(
        max_length=16,
        choices=Order.OrderType.choices,
        blank=True,
    )
    price = models.DecimalField(
        max_digits=24,
        decimal_places=10,
        null=True,
        blank=True,
    )
    volume = models.DecimalField(max_digits=20, decimal_places=8)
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
    idempotency_key = models.CharField(max_length=128)
    payload_hash = models.CharField(max_length=64)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    risk_code = models.CharField(max_length=64, blank=True)
    risk_message = models.CharField(max_length=255, blank=True)
    risk_details = models.JSONField(default=dict, blank=True)
    execution_details = models.JSONField(default=dict, blank=True)
    external_id = models.CharField(max_length=128, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("user", "idempotency_key"),
                name="unique_user_trade_idempotency_key",
            ),
            models.CheckConstraint(
                condition=Q(volume__gt=0),
                name="trade_request_volume_gt_zero",
            ),
        ]
        indexes = [
            models.Index(fields=("account", "-created_at")),
            models.Index(fields=("user", "-created_at")),
        ]

    def __str__(self):
        return f"{self.operation} {self.id}"


class AuditEvent(UUIDTimeStampedModel):
    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="audit_events",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="trading_audit_events",
        null=True,
        blank=True,
    )
    trade_request = models.ForeignKey(
        TradeRequest,
        on_delete=models.SET_NULL,
        related_name="audit_events",
        null=True,
        blank=True,
    )
    event_type = models.CharField(max_length=64)
    details = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("account", "-created_at")),
        ]

    def __str__(self):
        return f"{self.event_type}: {self.account}"
