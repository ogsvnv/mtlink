from rest_framework import serializers

from apps.trading.models import (
    Deal,
    Order,
    Position,
    RiskProfile,
    TradeRequest,
)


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


class TradeRequestInputSerializer(serializers.Serializer):
    operation = serializers.ChoiceField(
        choices=TradeRequest.Operation.choices
    )
    symbol = serializers.CharField(max_length=32, required=False)
    position_id = serializers.UUIDField(required=False)
    volume = serializers.DecimalField(
        max_digits=20,
        decimal_places=8,
        min_value=0,
        required=False,
    )
    stop_loss = serializers.DecimalField(
        max_digits=24,
        decimal_places=10,
        min_value=0,
        required=False,
        allow_null=True,
    )
    take_profit = serializers.DecimalField(
        max_digits=24,
        decimal_places=10,
        min_value=0,
        required=False,
        allow_null=True,
    )

    def validate(self, attrs):
        operation = attrs["operation"]
        if operation in (
            TradeRequest.Operation.MARKET_BUY,
            TradeRequest.Operation.MARKET_SELL,
        ):
            if not attrs.get("symbol"):
                raise serializers.ValidationError(
                    {"symbol": "A symbol is required for a market order."}
                )
            if attrs.get("volume") is None or attrs["volume"] <= 0:
                raise serializers.ValidationError(
                    {"volume": "A positive volume is required."}
                )
            if attrs.get("position_id"):
                raise serializers.ValidationError(
                    {"position_id": "Position ID is valid only for close requests."}
                )
        else:
            if not attrs.get("position_id"):
                raise serializers.ValidationError(
                    {"position_id": "A position ID is required to close a position."}
                )
            if (
                attrs.get("symbol")
                or attrs.get("stop_loss") is not None
                or attrs.get("take_profit") is not None
            ):
                raise serializers.ValidationError(
                    "Symbol and protective prices are not accepted for close requests."
                )
            if attrs.get("volume") is not None and attrs["volume"] <= 0:
                raise serializers.ValidationError(
                    {"volume": "Close volume must be positive."}
                )
        return attrs


class TradeRequestSerializer(serializers.ModelSerializer):
    symbol = serializers.CharField(
        source="instrument.symbol",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = TradeRequest
        fields = (
            "id",
            "account",
            "operation",
            "source",
            "symbol",
            "position",
            "volume",
            "stop_loss",
            "take_profit",
            "status",
            "risk_code",
            "risk_message",
            "risk_details",
            "execution_details",
            "external_id",
            "created_at",
            "completed_at",
        )
        read_only_fields = fields


class RiskProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = RiskProfile
        fields = (
            "trading_enabled",
            "is_halted",
            "halt_reason",
            "halted_at",
            "max_order_volume",
            "max_open_positions",
            "max_spread_points",
            "max_quote_age_seconds",
            "allowed_symbols",
            "max_daily_loss",
            "max_drawdown_percent",
            "require_stop_loss",
            "require_take_profit",
        )
        read_only_fields = fields
