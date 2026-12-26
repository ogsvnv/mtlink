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
