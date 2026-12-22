from django.contrib import admin

from apps.market.models import Quote, TradingInstrument


@admin.register(TradingInstrument)
class TradingInstrumentAdmin(admin.ModelAdmin):
    list_display = ("symbol", "display_name", "broker", "asset_class", "is_active")
    list_filter = ("broker", "asset_class", "is_active")
    search_fields = ("symbol", "display_name")


@admin.register(Quote)
class QuoteAdmin(admin.ModelAdmin):
    list_display = ("account", "instrument", "bid", "ask", "observed_at")
    list_filter = ("source",)
