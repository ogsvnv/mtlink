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
            "status",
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
            "rejection_reason",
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
    comment = serializers.CharField(
        max_length=31,
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )
    position_id = serializers.UUIDField(required=False)
    order_id = serializers.UUIDField(required=False)
    side = serializers.ChoiceField(choices=Order.Side.choices, required=False)
    order_type = serializers.ChoiceField(
        choices=(
            (Order.OrderType.LIMIT, Order.OrderType.LIMIT.label),
            (Order.OrderType.STOP, Order.OrderType.STOP.label),
        ),
        required=False,
    )
    price = serializers.DecimalField(
        max_digits=24,
        decimal_places=10,
        min_value=0,
        required=False,
    )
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
        if attrs.get("comment") and operation not in (
            TradeRequest.Operation.MARKET_BUY,
            TradeRequest.Operation.MARKET_SELL,
            TradeRequest.Operation.PLACE_PENDING_ORDER,
        ):
            raise serializers.ValidationError(
                {"comment": "Comments are only supported for new orders."}
            )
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
            if attrs.get("position_id") or attrs.get("order_id"):
                raise serializers.ValidationError(
                    "Position and order IDs are not accepted for market orders."
                )
        elif operation == TradeRequest.Operation.CLOSE_POSITION:
            if not attrs.get("position_id"):
                raise serializers.ValidationError(
                    {"position_id": "A position ID is required to close a position."}
                )
            if (
                attrs.get("symbol")
                or attrs.get("order_id")
                or attrs.get("side")
                or attrs.get("order_type")
                or attrs.get("price") is not None
                or attrs.get("stop_loss") is not None
                or attrs.get("take_profit") is not None
            ):
                raise serializers.ValidationError(
                    "Only position_id and optional volume are accepted for close requests."
                )
            if attrs.get("volume") is not None and attrs["volume"] <= 0:
                raise serializers.ValidationError(
                    {"volume": "Close volume must be positive."}
                )
        elif operation == TradeRequest.Operation.PLACE_PENDING_ORDER:
            required = ("symbol", "side", "order_type", "price", "volume")
            missing = [field for field in required if attrs.get(field) is None]
            if missing:
                raise serializers.ValidationError({
                    field: "This field is required for a pending order."
                    for field in missing
                })
            if not attrs["symbol"] or attrs["price"] <= 0 or attrs["volume"] <= 0:
                raise serializers.ValidationError(
                    "Pending order symbol, price and volume must be positive."
                )
            if attrs.get("order_id") or attrs.get("position_id"):
                raise serializers.ValidationError(
                    "Order and position IDs are not accepted when placing an order."
                )
        elif operation == TradeRequest.Operation.MODIFY_PENDING_ORDER:
            if not attrs.get("order_id"):
                raise serializers.ValidationError(
                    {"order_id": "An order ID is required to modify an order."}
                )
            fields = ("volume", "price", "stop_loss", "take_profit")
            if not any(field in attrs for field in fields):
                raise serializers.ValidationError(
                    "At least one order field must be supplied for modification."
                )
            if attrs.get("volume") is not None and attrs["volume"] <= 0:
                raise serializers.ValidationError(
                    {"volume": "Order volume must be positive."}
                )
            if attrs.get("price") is not None and attrs["price"] <= 0:
                raise serializers.ValidationError(
                    {"price": "Order price must be positive."}
                )
        elif operation == TradeRequest.Operation.MODIFY_POSITION_PROTECTION:
            if not attrs.get("position_id"):
                raise serializers.ValidationError(
                    {"position_id": "A position ID is required to modify protection."}
                )
            if not any(field in attrs for field in ("stop_loss", "take_profit")):
                raise serializers.ValidationError(
                    "At least one protective level must be supplied."
                )
            unexpected = set(attrs) - {
                "operation",
                "position_id",
                "stop_loss",
                "take_profit",
            }
            if unexpected:
                raise serializers.ValidationError(
                    "Only position_id, stop_loss and take_profit are accepted."
                )
        elif operation == TradeRequest.Operation.CANCEL_PENDING_ORDER:
            if not attrs.get("order_id"):
                raise serializers.ValidationError(
                    {"order_id": "An order ID is required to cancel an order."}
                )
            if len(attrs) != 2:
                raise serializers.ValidationError(
                    "Only operation and order_id are accepted for cancellation."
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
            "order",
            "side",
            "order_type",
            "price",
            "volume",
            "stop_loss",
            "take_profit",
            "comment",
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
