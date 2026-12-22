from rest_framework import serializers

from apps.market.models import Quote, TradingInstrument


class TradingInstrumentSerializer(serializers.ModelSerializer):
    broker = serializers.CharField(source="broker.slug", read_only=True)

    class Meta:
        model = TradingInstrument
        fields = (
            "id",
            "broker",
            "symbol",
            "display_name",
            "asset_class",
            "base_currency",
            "quote_currency",
            "digits",
            "point",
            "contract_size",
        )
        read_only_fields = fields


class QuoteSerializer(serializers.ModelSerializer):
    symbol = serializers.CharField(source="instrument.symbol", read_only=True)

    class Meta:
        model = Quote
        fields = ("id", "symbol", "bid", "ask", "source", "observed_at")
        read_only_fields = fields
