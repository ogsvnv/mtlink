from rest_framework import serializers

from apps.market.models import Quote, TradingInstrument


class TradingInstrumentSerializer(serializers.ModelSerializer):
    broker = serializers.CharField(source="broker.slug", read_only=True)
    specification_available = serializers.SerializerMethodField()
    volume_constraints_available = serializers.SerializerMethodField()

    def get_specification_available(self, obj):
        return obj.point is not None and obj.contract_size is not None

    def get_volume_constraints_available(self, obj):
        return all(
            value is not None
            for value in (obj.min_volume, obj.max_volume, obj.volume_step)
        )

    class Meta:
        model = TradingInstrument
        fields = (
            "id",
            "broker",
            "symbol",
            "canonical_symbol",
            "display_name",
            "group_path",
            "asset_class",
            "base_currency",
            "quote_currency",
            "digits",
            "point",
            "tick_size",
            "contract_size",
            "min_volume",
            "max_volume",
            "volume_step",
            "specification_available",
            "volume_constraints_available",
            "is_active",
        )
        read_only_fields = fields


class QuoteSerializer(serializers.ModelSerializer):
    symbol = serializers.CharField(source="instrument.symbol", read_only=True)

    class Meta:
        model = Quote
        fields = (
            "id",
            "symbol",
            "source",
            "bid",
            "ask",
            "observed_at",
        )
        read_only_fields = fields


class MarketBarSerializer(serializers.Serializer):
    time = serializers.DateTimeField()
    open = serializers.DecimalField(max_digits=24, decimal_places=10)
    high = serializers.DecimalField(max_digits=24, decimal_places=10)
    low = serializers.DecimalField(max_digits=24, decimal_places=10)
    close = serializers.DecimalField(max_digits=24, decimal_places=10)
    volume = serializers.DecimalField(max_digits=24, decimal_places=8)
    volume_type = serializers.CharField(default="unknown")
