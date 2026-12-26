import uuid

from django.conf import settings
from django.db import models

from apps.core.models import UUIDTimeStampedModel


class AdvisorScript(UUIDTimeStampedModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="advisor_scripts",
    )
    name = models.CharField(max_length=120)
    # Developer version, independent of SDK_VERSION.
    version = models.CharField(max_length=32)
    code = models.TextField()
    sha256 = models.CharField(max_length=64)
    size_bytes = models.PositiveIntegerField()
    parameter_schema = models.JSONField(default=dict)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("user", "sha256"),
                name="unique_user_advisor_script_sha256",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.version})"


class AdvisorInstance(UUIDTimeStampedModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="advisor_instances",
    )
    advisor_script = models.ForeignKey(
        AdvisorScript,
        on_delete=models.PROTECT,
        related_name="instances",
    )
    name = models.CharField(max_length=120)
    parameters = models.JSONField(default=dict)

    class Meta:
        ordering = ("-updated_at", "-created_at")

    def __str__(self):
        return f"{self.name} ({self.advisor_script.version})"


class AdvisorRun(UUIDTimeStampedModel):
    class Status(models.TextChoices):
        CREATED = "created", "Created"
        QUEUED = "queued", "Queued"
        STARTING = "starting", "Starting"
        RUNNING = "running", "Running"
        STOPPING = "stopping", "Stopping"
        STOPPED = "stopped", "Stopped"
        FAILED = "failed", "Failed"

    class DesiredState(models.TextChoices):
        RUNNING = "running", "Running"
        STOPPED = "stopped", "Stopped"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="advisor_runs",
    )
    advisor_instance = models.ForeignKey(
        AdvisorInstance,
        on_delete=models.PROTECT,
        related_name="runs",
    )
    account = models.ForeignKey(
        "accounts.TradingAccount",
        on_delete=models.PROTECT,
        related_name="advisor_runs",
    )
    instrument = models.ForeignKey(
        "market.TradingInstrument",
        on_delete=models.PROTECT,
        related_name="advisor_runs",
    )
    feed = models.ForeignKey(
        "market.MarketDataFeed",
        on_delete=models.PROTECT,
        related_name="advisor_runs",
    )
    name = models.CharField(max_length=120)
    timeframe = models.CharField(max_length=4)
    parameters = models.JSONField(default=dict)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.CREATED,
    )
    desired_state = models.CharField(
        max_length=8,
        choices=DesiredState.choices,
        default=DesiredState.STOPPED,
    )
    restart_requested = models.BooleanField(default=False)
    generation = models.PositiveIntegerField(default=0)
    worker_id = models.CharField(max_length=128, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    stopped_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=64, blank=True)
    last_error_message = models.CharField(max_length=255, blank=True)
    live_trading_confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("advisor_instance", "account", "instrument", "timeframe"),
                condition=models.Q(
                    status__in=(
                        "queued",
                        "starting",
                        "running",
                        "stopping",
                    )
                ),
                name="unique_active_advisor_run",
            ),
        ]
        indexes = [
            models.Index(
                fields=("status", "lease_expires_at"),
                name="advisor_run_lease_idx",
            ),
            models.Index(
                fields=("user", "-created_at"),
                name="advisor_run_user_created_idx",
            ),
            models.Index(
                fields=("worker_id", "status"),
                name="advisor_run_worker_idx",
            ),
        ]

    def __str__(self):
        return f"{self.name} [{self.status}]"


class AdvisorLog(UUIDTimeStampedModel):
    class Level(models.TextChoices):
        DEBUG = "debug", "Debug"
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="advisor_logs",
    )
    advisor_instance = models.ForeignKey(
        AdvisorInstance,
        on_delete=models.SET_NULL,
        related_name="logs",
        null=True,
        blank=True,
    )
    run = models.ForeignKey(
        AdvisorRun,
        on_delete=models.SET_NULL,
        related_name="logs",
        null=True,
        blank=True,
    )
    event_id = models.UUIDField(default=uuid.uuid4, editable=False)
    advisor_name = models.CharField(max_length=120)
    run_name = models.CharField(max_length=120)
    symbol = models.CharField(max_length=64)
    timeframe = models.CharField(max_length=4)
    generation = models.PositiveIntegerField()
    level = models.CharField(max_length=8, choices=Level.choices)
    message = models.CharField(max_length=1000)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(
                fields=("user", "-created_at"),
                name="advisor_log_user_time_idx",
            ),
            models.Index(
                fields=("advisor_instance", "-created_at"),
                name="advisor_log_instance_time_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("user", "event_id"),
                name="advisor_log_event_unique",
            ),
        ]

    def __str__(self):
        return f"{self.advisor_name}: {self.message[:80]}"
