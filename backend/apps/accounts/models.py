from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import UUIDTimeStampedModel


class Broker(UUIDTimeStampedModel):
    slug = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=120)
    web_terminal_url = models.URLField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    adapter_key = models.CharField(max_length=64)
    capabilities = models.JSONField(default=dict)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name


class BrokerServer(UUIDTimeStampedModel):
    broker = models.ForeignKey(
        Broker,
        on_delete=models.CASCADE,
        related_name="servers",
    )
    name = models.CharField(max_length=128)
    ws_host = models.CharField(max_length=255, blank=True)
    tls_server_name = models.CharField(max_length=255, blank=True)
    server_time_offset_seconds = models.IntegerField(default=0)
    is_demo = models.BooleanField(default=False)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(
                fields=("broker", "name"),
                name="unique_broker_server_name",
            ),
            models.CheckConstraint(
                condition=(
                    Q(server_time_offset_seconds__gte=-50400)
                    & Q(server_time_offset_seconds__lte=50400)
                ),
                name="broker_server_time_offset_bounds",
            ),
            models.UniqueConstraint(
                fields=("broker",),
                condition=Q(is_default=True),
                name="unique_default_broker_server",
            ),
        ]

    def __str__(self):
        return f"{self.broker.slug}:{self.name}"


class TradingAccount(UUIDTimeStampedModel):
    class Environment(models.TextChoices):
        DEMO = "demo", "Demo"
        REAL = "real", "Real"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="trading_accounts",
    )
    broker = models.ForeignKey(
        Broker,
        on_delete=models.PROTECT,
        related_name="accounts",
    )
    name = models.CharField(max_length=120)
    environment = models.CharField(
        max_length=8,
        choices=Environment.choices,
        default=Environment.DEMO,
    )
    external_id = models.CharField(max_length=128, blank=True)
    server = models.CharField(max_length=128, blank=True)
    currency = models.CharField(max_length=8, blank=True)
    leverage = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(
                fields=("user", "broker", "environment", "name"),
                name="unique_user_broker_account_name",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.broker.slug})"


class AccountTerminalPreference(UUIDTimeStampedModel):
    account = models.OneToOneField(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="terminal_preferences",
    )
    active_symbols = models.JSONField(default=list)

    def __str__(self):
        return f"Terminal preferences: {self.account}"


class AccountCredential(UUIDTimeStampedModel):
    account = models.OneToOneField(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="credentials",
    )
    password_encrypted = models.TextField()

    def __str__(self):
        return f"Credentials: {self.account}"


class AccountConnection(UUIDTimeStampedModel):
    class Status(models.TextChoices):
        CONNECTED = "connected", "Connected"
        DISCONNECTED = "disconnected", "Disconnected"
        ERROR = "error", "Error"

    account = models.OneToOneField(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="connection",
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.DISCONNECTED,
    )
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_connected_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=64, blank=True)

    def __str__(self):
        return f"{self.account}: {self.status}"


class AccountSnapshot(UUIDTimeStampedModel):
    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.CASCADE,
        related_name="snapshots",
    )
    source = models.CharField(max_length=64)
    observed_at = models.DateTimeField()
    balance = models.DecimalField(max_digits=24, decimal_places=8)
    equity = models.DecimalField(max_digits=24, decimal_places=8)
    margin = models.DecimalField(max_digits=24, decimal_places=8)
    free_margin = models.DecimalField(
        max_digits=24,
        decimal_places=8,
        null=True,
        blank=True,
    )
    credit = models.DecimalField(max_digits=24, decimal_places=8, default=0)
    currency = models.CharField(max_length=8)

    class Meta:
        ordering = ("-observed_at",)
        indexes = [
            models.Index(fields=("account", "-observed_at")),
        ]

    def __str__(self):
        return f"{self.account} @ {self.observed_at:%Y-%m-%d %H:%M:%S}"
