from django.contrib import admin

from apps.accounts.models import (
    AccountConnection,
    AccountSnapshot,
    Broker,
    BrokerServer,
    TradingAccount,
)


class BrokerServerInline(admin.TabularInline):
    model = BrokerServer
    extra = 0
    fields = (
        "name", "is_demo", "is_default", "ws_host", "tls_server_name",
        "server_time_offset_seconds", "is_active",
    )


@admin.register(Broker)
class BrokerAdmin(admin.ModelAdmin):
    inlines = (BrokerServerInline,)
    list_display = ("name", "slug", "adapter_key", "web_terminal_url", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "slug", "web_terminal_url")


@admin.register(TradingAccount)
class TradingAccountAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "broker", "environment", "external_id")
    list_filter = ("environment", "broker")
    search_fields = ("name", "external_id", "user__username")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(AccountConnection)
class AccountConnectionAdmin(admin.ModelAdmin):
    list_display = ("account", "status", "last_checked_at", "last_error_code")
    list_filter = ("status",)


@admin.register(AccountSnapshot)
class AccountSnapshotAdmin(admin.ModelAdmin):
    list_display = ("account", "balance", "equity", "currency", "observed_at")
    list_filter = ("source", "currency")
