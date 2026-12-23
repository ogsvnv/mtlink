from django.contrib import admin

from apps.market.models import (
    BrokerSymbolMapping,
    BrokerSymbolRule,
    Quote,
    TradingInstrument,
)


@admin.register(TradingInstrument)
class TradingInstrumentAdmin(admin.ModelAdmin):
    list_display = ("symbol", "display_name", "broker", "asset_class", "is_active")
    list_filter = ("broker", "asset_class", "is_active")
    search_fields = ("symbol", "display_name")


@admin.register(Quote)
class QuoteAdmin(admin.ModelAdmin):
    list_display = ("account", "instrument", "bid", "ask", "observed_at")
    list_filter = ("source",)

@admin.register(BrokerSymbolMapping)
class BrokerSymbolMappingAdmin(admin.ModelAdmin):
    list_display = ("broker", "broker_symbol", "canonical_symbol")
    list_filter = ("broker",)
    search_fields = ("broker_symbol", "canonical_symbol")


@admin.register(BrokerSymbolRule)
class BrokerSymbolRuleAdmin(admin.ModelAdmin):
    list_display = ("broker", "prefix", "suffix", "priority", "is_active")
    list_filter = ("broker", "is_active")