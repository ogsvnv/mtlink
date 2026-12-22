from django.contrib import admin

from apps.trading.models import (
    AccountRiskState,
    AuditEvent,
    Deal,
    Order,
    Position,
    RiskProfile,
    TradeRequest,
)


@admin.register(Position)
class PositionAdmin(admin.ModelAdmin):
    list_display = ("external_id", "account", "instrument", "side", "volume", "profit")
    list_filter = ("side", "status", "instrument__broker")
    search_fields = ("external_id", "account__name", "instrument__symbol")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "external_id",
        "account",
        "instrument",
        "order_type",
        "status",
        "rejection_reason",
    )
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


@admin.register(RiskProfile)
class RiskProfileAdmin(admin.ModelAdmin):
    list_display = (
        "account",
        "trading_enabled",
        "is_halted",
        "max_order_volume",
        "max_open_positions",
        "max_spread_points",
        "max_daily_loss",
        "max_drawdown_percent",
        "require_stop_loss",
        "require_take_profit",
    )
    list_filter = (
        "trading_enabled",
        "is_halted",
        "require_stop_loss",
        "require_take_profit",
    )


@admin.register(AccountRiskState)
class AccountRiskStateAdmin(admin.ModelAdmin):
    list_display = (
        "account",
        "trading_date",
        "day_start_equity",
        "equity_peak",
        "updated_at",
    )
    readonly_fields = tuple(
        field.name for field in AccountRiskState._meta.fields
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TradeRequest)
class TradeRequestAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "user",
        "account",
        "operation",
        "order",
        "volume",
        "status",
        "risk_code",
    )
    list_filter = ("status", "operation", "source")
    search_fields = ("idempotency_key", "external_id")
    readonly_fields = tuple(
        field.name for field in TradeRequest._meta.fields
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "account", "actor", "event_type")
    list_filter = ("event_type",)
    readonly_fields = tuple(
        field.name for field in AuditEvent._meta.fields
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
