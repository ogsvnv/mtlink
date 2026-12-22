from django.contrib import admin

from apps.trading.models import Deal, Order, Position


@admin.register(Position)
class PositionAdmin(admin.ModelAdmin):
    list_display = ("external_id", "account", "instrument", "side", "volume", "profit")
    list_filter = ("side", "status", "instrument__broker")
    search_fields = ("external_id", "account__name", "instrument__symbol")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("external_id", "account", "instrument", "order_type", "status")
    list_filter = ("side", "order_type", "status")


@admin.register(Deal)
class DealAdmin(admin.ModelAdmin):
    list_display = (
        "external_id",
        "account",
        "instrument",
        "side",
        "profit",
        "executed_at",
    )
    list_filter = ("side", "entry_type")
