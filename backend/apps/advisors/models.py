import uuid

from django.conf import settings
from django.db import models

from apps.core.models import UUIDTimeStampedModel


def advisor_file_upload_path(instance, filename):
    suffix = models.FileField().generate_filename if False else ""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else "py"
    return f"advisors/{instance.user_id}/{uuid.uuid4().hex}.{extension}"


class AdvisorFile(UUIDTimeStampedModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="advisor_files",
    )
    name = models.CharField(max_length=120)
    file = models.FileField(upload_to=advisor_file_upload_path)
    sha256 = models.CharField(max_length=64)
    size_bytes = models.PositiveIntegerField()

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("user", "sha256"),
                name="unique_user_advisor_file_sha256",
            ),
        ]

    def __str__(self):
        return self.name
