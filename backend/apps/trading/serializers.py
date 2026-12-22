from rest_framework import serializers

from apps.trading.models import Deal, Order, Position


class PositionSerializer(serializers.ModelSerializer):
    symbol = serializers.CharField(source="instrument.symbol", read_only=True)

    class Meta:
        model = Position
        fields = (
            "id",
            "external_id",
            "symbol",
            "side",
            "volume",
            "open_price",
            "stop_loss",
            "take_profit",
            "profit",
            "swap",
            "commission",
            "opened_at",
        )
        read_only_fields = fields


class OrderSerializer(serializers.ModelSerializer):
    symbol = serializers.CharField(source="instrument.symbol", read_only=True)

    class Meta:
        model = Order
        fields = (
            "id",
            "external_id",
            "symbol",
            "side",
            "order_type",
            "status",
            "volume",
            "price",
            "stop_loss",
            "take_profit",
            "created_at_broker",
        )
        read_only_fields = fields


class DealSerializer(serializers.ModelSerializer):
    symbol = serializers.CharField(source="instrument.symbol", read_only=True)

    class Meta:
        model = Deal
        fields = (
            "id",
            "external_id",
            "external_order_id",
            "external_position_id",
            "symbol",
            "side",
            "entry_type",
            "volume",
            "price",
            "profit",
            "commission",
            "swap",
            "executed_at",
        )
        read_only_fields = fields
