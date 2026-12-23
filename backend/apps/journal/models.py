from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import TradingAccount
from apps.core.models import UUIDTimeStampedModel


class JournalEvent(UUIDTimeStampedModel):
    class Level(models.TextChoices):
        DEBUG = "debug", "Debug"
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"
        CRITICAL = "critical", "Critical"

    class Subsystem(models.TextChoices):
        SYSTEM = "system", "System"
        NETWORK = "network", "Network"
        TRADE = "trade", "Trade"
        GATEWAY = "gateway", "Gateway"
        ADVISOR = "advisor", "Advisor"

    class Source(models.TextChoices):
        MTLINK = "mtlink", "MT Link"
        MT5_ADAPTER = "mt5_adapter", "MT5 Adapter"
        ADVISOR = "advisor", "Advisor"
        EXTERNAL = "external", "External"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="journal_events",
    )
    account = models.ForeignKey(
        TradingAccount,
        on_delete=models.SET_NULL,
        related_name="journal_events",
        null=True,
        blank=True,
    )
    occurred_at = models.DateTimeField(default=timezone.now)
    level = models.CharField(max_length=10, choices=Level.choices)
    subsystem = models.CharField(max_length=10, choices=Subsystem.choices)
    source = models.CharField(
        max_length=16,
        choices=Source.choices,
        default=Source.MTLINK,
    )
    source_event_id = models.CharField(max_length=128, blank=True, default="")
    source_payload_hash = models.CharField(max_length=64, blank=True, default="")
    source_ref = models.CharField(max_length=128, blank=True, default="")
    code = models.CharField(max_length=100)
    message = models.CharField(max_length=2000)
    correlation_id = models.CharField(max_length=128, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-occurred_at", "-id")
        indexes = [
            models.Index(
                fields=("user", "-occurred_at"),
                name="journal_user_time_idx",
            ),
            models.Index(
                fields=("account", "-occurred_at"),
                name="journal_acct_time_idx",
            ),
            models.Index(
                fields=("account", "subsystem", "-occurred_at"),
                name="journal_acct_sub_time_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("user", "source", "source_event_id"),
                condition=~Q(source_event_id=""),
                name="journal_source_event_unique",
            ),
        ]

    def __str__(self):
        return f"{self.code}: {self.message[:80]}"
