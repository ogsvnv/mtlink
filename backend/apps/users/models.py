import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)


class UserPreference(models.Model):
    TIMEFRAME_CHOICES = [
        ("M1", "M1"),
        ("M5", "M5"),
        ("M15", "M15"),
        ("M30", "M30"),
        ("H1", "H1"),
        ("H4", "H4"),
        ("D1", "D1"),
    ]
    CHART_TYPE_CHOICES = [
        ("candles", "Candles"),
        ("line", "Line"),
        ("bars", "Bars"),
    ]

    user = models.OneToOneField(
        "users.User",
        on_delete=models.CASCADE,
        related_name="preferences",
    )
    default_timeframe = models.CharField(
        max_length=3,
        choices=TIMEFRAME_CHOICES,
        default="M5",
    )
    default_chart_type = models.CharField(
        max_length=10,
        choices=CHART_TYPE_CHOICES,
        default="candles",
    )
    show_market_watch = models.BooleanField(default=True)

    def __str__(self):
        return f"Preferences for {self.user.username}"
