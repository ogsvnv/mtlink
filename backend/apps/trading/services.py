import hashlib
import json
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import TradingAccount
from apps.gateway.exceptions import (
    GatewayExecutionUnknown,
    GatewayUnavailable,
)
from apps.gateway.registry import get_gateway
from apps.market.symbols import (
    AmbiguousBrokerSymbolError,
    resolve_broker_instrument,
)
from apps.trading.models import (
    AuditEvent,
    Order,
    Position,
    RiskProfile,
    TradeRequest,
)
from apps.trading.risk import RiskManager


class IdempotencyConflict(Exception):
    pass


def _canonical_decimal(value):
    if value is None:
        return ""
    return format(value.normalize(), "f")


def _payload_hash(account, payload):
    canonical = {
        "account_id": str(account.pk),
        "operation": payload["operation"],
        "symbol": payload.get("symbol", ""),
        "position_id": str(payload.get("position_id") or ""),
        "order_id": str(payload.get("order_id") or ""),
        "side": payload.get("side", ""),
        "order_type": payload.get("order_type", ""),
        "price": _canonical_decimal(payload.get("price")),
        "volume": _canonical_decimal(payload.get("volume")),
        "stop_loss": _canonical_decimal(payload.get("stop_loss")),
        "take_profit": _canonical_decimal(payload.get("take_profit")),
        "comment": payload.get("comment", ""),
        "stop_loss_provided": "stop_loss" in payload,
        "take_profit_provided": "take_profit" in payload,
    }
    encoded = json.dumps(
        canonical,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _get_or_create_idempotent_request(
    user,
    account,
    payload,
    idempotency_key,
    payload_hash,
    source=TradeRequest.Source.MANUAL,
):
    existing = TradeRequest.objects.filter(
        user=user,
        idempotency_key=idempotency_key,
    ).first()
    if existing is not None:
        if existing.payload_hash != payload_hash:
            raise IdempotencyConflict(
                "This Idempotency-Key was already used with another payload."
            )
        return existing, False

    instrument = None
    position = None
    order = None
    volume = payload.get("volume")
    side = payload.get("side", "")
    order_type = payload.get("order_type", "")
    price = payload.get("price")
    stop_loss = payload.get("stop_loss")
    take_profit = payload.get("take_profit")
    operation = payload["operation"]

    if operation in (
        TradeRequest.Operation.CLOSE_POSITION,
        TradeRequest.Operation.MODIFY_POSITION_PROTECTION,
    ):
        position = Position.objects.select_for_update().filter(
            pk=payload["position_id"],
            account=account,
        ).first()
        if position is None:
            raise ValueError("Position not found for this account.")
        instrument = position.instrument
        if operation == TradeRequest.Operation.CLOSE_POSITION:
            volume = volume or position.volume
        else:
            volume = position.volume
            side = position.side
            stop_loss = payload.get("stop_loss", position.stop_loss)
            take_profit = payload.get("take_profit", position.take_profit)
    elif operation in (
        TradeRequest.Operation.MODIFY_PENDING_ORDER,
        TradeRequest.Operation.CANCEL_PENDING_ORDER,
    ):
        order = Order.objects.select_for_update().filter(
            pk=payload["order_id"],
            account=account,
        ).first()
        if order is None:
            raise ValueError("Order not found for this account.")
        instrument = order.instrument
        side = order.side
        order_type = order.order_type
        volume = volume if volume is not None else order.volume
        price = price if price is not None else order.price
        stop_loss = payload.get("stop_loss", order.stop_loss)
        take_profit = payload.get("take_profit", order.take_profit)
    else:
        try:
            instrument = resolve_broker_instrument(
                account.broker, payload["symbol"]
            )
        except AmbiguousBrokerSymbolError as error:
            raise ValueError(str(error)) from None
        if instrument is None:
            raise ValueError("Instrument not found for this account broker.")

    request = TradeRequest(
        user=user,
        account=account,
        instrument=instrument,
        position=position,
        order=order,
        operation=operation,
        source=source,
        side=side,
        order_type=order_type,
        price=price,
        volume=volume,
        stop_loss=stop_loss,
        take_profit=take_profit,
        comment=payload.get("comment", ""),
        idempotency_key=idempotency_key,
        payload_hash=payload_hash,
    )
    try:
        with transaction.atomic():
            request.save(force_insert=True)
    except IntegrityError:
        existing = TradeRequest.objects.filter(
            user=user,
            idempotency_key=idempotency_key,
        ).first()
        if existing is None:
            raise
        if existing.payload_hash != payload_hash:
            raise IdempotencyConflict(
                "This Idempotency-Key was already used with another payload."
            )
        return existing, False

    return request, True


@transaction.atomic
def submit_trade_request(
    user,
    account_id,
    payload,
    idempotency_key,
    source=TradeRequest.Source.MANUAL,
):
    if not idempotency_key or len(idempotency_key) > 128:
        raise ValueError("Idempotency-Key must contain 1 to 128 characters.")

    account = TradingAccount.objects.select_for_update().select_related(
        "broker"
    ).filter(pk=account_id, user=user).first()
    if account is None:
        raise ValueError("Account not found.")

    request_hash = _payload_hash(account, payload)
    trade_request, created = _get_or_create_idempotent_request(
        user=user,
        account=account,
        payload=payload,
        idempotency_key=idempotency_key,
        payload_hash=request_hash,
        source=source,
    )
    if not created:
        return trade_request, False

    AuditEvent.objects.create(
        account=account,
        actor=user,
        trade_request=trade_request,
        event_type="trade_request_created",
        details={
            "operation": trade_request.operation,
            "volume": str(trade_request.volume),
            "instrument": (
                trade_request.instrument.symbol
                if trade_request.instrument_id
                else None
            ),
            "position_id": (
                str(trade_request.position_id)
                if trade_request.position_id
                else None
            ),
        },
    )

    RiskProfile.objects.get_or_create(account=account)
    try:
        gateway = get_gateway(account)
        decision = RiskManager().evaluate(trade_request, gateway)
    except GatewayUnavailable:
        decision = None

    if decision is None:
        trade_request.status = TradeRequest.Status.RISK_REJECTED
        trade_request.risk_code = "gateway_unavailable"
        trade_request.risk_message = "The configured trading gateway is unavailable."
        trade_request.risk_details = {}
        trade_request.completed_at = timezone.now()
        trade_request.save(
            update_fields=(
                "status",
                "risk_code",
                "risk_message",
                "risk_details",
                "completed_at",
                "updated_at",
            )
        )
        AuditEvent.objects.create(
            account=account,
            actor=user,
            trade_request=trade_request,
            event_type="trade_risk_rejected",
            details={"code": trade_request.risk_code},
        )
        return trade_request, True

    trade_request.risk_code = decision.code
    trade_request.risk_message = decision.message
    trade_request.risk_details = decision.details
    AuditEvent.objects.create(
        account=account,
        actor=user,
        trade_request=trade_request,
        event_type=(
            "trade_risk_approved" if decision.approved else "trade_risk_rejected"
        ),
        details={
            "code": decision.code,
            "message": decision.message,
            "details": decision.details,
        },
    )

    if not decision.approved:
        trade_request.status = TradeRequest.Status.RISK_REJECTED
        trade_request.completed_at = timezone.now()
        trade_request.save(
            update_fields=(
                "status",
                "risk_code",
                "risk_message",
                "risk_details",
                "completed_at",
                "updated_at",
            )
        )
        return trade_request, True

    try:
        with transaction.atomic():
            operation = trade_request.operation
            if operation == TradeRequest.Operation.CLOSE_POSITION:
                result = gateway.close_position(
                    account=account,
                    position=trade_request.position,
                    volume=trade_request.volume,
                )
            elif operation == TradeRequest.Operation.MODIFY_POSITION_PROTECTION:
                result = gateway.modify_position_protection(
                    account=account,
                    position=trade_request.position,
                    stop_loss=trade_request.stop_loss,
                    take_profit=trade_request.take_profit,
                )
            elif operation in (
                TradeRequest.Operation.MARKET_BUY,
                TradeRequest.Operation.MARKET_SELL,
            ):
                side = (
                    Position.Side.BUY
                    if operation == TradeRequest.Operation.MARKET_BUY
                    else Position.Side.SELL
                )
                result = gateway.execute_market_order(
                    account=account,
                    instrument=trade_request.instrument,
                    side=side,
                    volume=trade_request.volume,
                    stop_loss=trade_request.stop_loss,
                    take_profit=trade_request.take_profit,
                    request_id=str(trade_request.pk),
                    comment=trade_request.comment,
                )
            elif operation == TradeRequest.Operation.PLACE_PENDING_ORDER:
                result = gateway.place_pending_order(
                    account=account,
                    instrument=trade_request.instrument,
                    side=trade_request.side,
                    order_type=trade_request.order_type,
                    volume=trade_request.volume,
                    price=trade_request.price,
                    stop_loss=trade_request.stop_loss,
                    take_profit=trade_request.take_profit,
                    request_id=str(trade_request.pk),
                    comment=trade_request.comment,
                )
            elif operation == TradeRequest.Operation.MODIFY_PENDING_ORDER:
                result = gateway.modify_pending_order(
                    account=account,
                    order=trade_request.order,
                    volume=trade_request.volume,
                    price=trade_request.price,
                    stop_loss=trade_request.stop_loss,
                    take_profit=trade_request.take_profit,
                )
            else:
                result = gateway.cancel_pending_order(
                    account=account,
                    order=trade_request.order,
                )
            if result.status not in ("filled", "partially_filled", "placed"):
                raise GatewayUnavailable(
                    "Gateway returned an unsupported execution status."
                )
            if operation == TradeRequest.Operation.PLACE_PENDING_ORDER:
                trade_request.order = Order.objects.select_for_update().get(
                    pk=result.details["order_id"],
                    account=account,
                )
    except GatewayExecutionUnknown as error:
        trade_request.status = TradeRequest.Status.UNKNOWN
        trade_request.risk_code = "execution_outcome_unknown"
        trade_request.risk_message = str(error)
        trade_request.completed_at = timezone.now()
        trade_request.save(
            update_fields=(
                "status",
                "risk_code",
                "risk_message",
                "completed_at",
                "updated_at",
            )
        )
        profile = RiskProfile.objects.select_for_update().get(account=account)
        profile.is_halted = True
        profile.halt_reason = (
            "A trade result is unconfirmed. Reconcile positions and deal history before resuming."
        )
        profile.halted_at = timezone.now()
        profile.save(
            update_fields=("is_halted", "halt_reason", "halted_at", "updated_at")
        )
        AuditEvent.objects.create(
            account=account,
            actor=user,
            trade_request=trade_request,
            event_type="trade_execution_unknown",
            details={"message": str(error)},
        )
        return trade_request, True
    except GatewayUnavailable as error:
        trade_request.status = TradeRequest.Status.FAILED
        trade_request.risk_code = "gateway_execution_failed"
        trade_request.risk_message = str(error)
        trade_request.completed_at = timezone.now()
        trade_request.save(
            update_fields=(
                "status",
                "risk_code",
                "risk_message",
                "completed_at",
                "updated_at",
            )
        )
        AuditEvent.objects.create(
            account=account,
            actor=user,
            trade_request=trade_request,
            event_type="trade_execution_failed",
            details={"error": str(error)},
        )
        return trade_request, True

    if result.status == "filled":
        trade_request.status = TradeRequest.Status.FILLED
    elif result.status == "partially_filled":
        trade_request.status = TradeRequest.Status.PARTIALLY_FILLED
    else:
        trade_request.status = TradeRequest.Status.PLACED
    trade_request.external_id = result.external_id
    trade_request.execution_details = result.details
    trade_request.completed_at = timezone.now()
    trade_request.save(
        update_fields=(
            "status",
            "external_id",
            "execution_details",
            "completed_at",
            "updated_at",
            "order",
        )
    )
    AuditEvent.objects.create(
        account=account,
        actor=user,
        trade_request=trade_request,
        event_type="trade_executed",
        details={
            "status": result.status,
            "external_id": result.external_id,
            "execution": result.details,
        },
    )
    return trade_request, True


def set_account_trading_enabled(user, account_id, enabled):
    account = TradingAccount.objects.select_related("broker").filter(
        pk=account_id,
        user=user,
    ).first()
    if account is None:
        raise ValueError("Account not found.")

    if enabled:
        gateway = get_gateway(account)
        if not gateway.capabilities.trading:
            raise ValueError("The configured broker gateway does not support trading.")
        health = gateway.test_connection(account)
        if not health.available:
            raise GatewayUnavailable(
                health.error_message
                or "Verify the broker connection before enabling trading."
            )

    with transaction.atomic():
        profile, _ = RiskProfile.objects.select_for_update().get_or_create(
            account=account
        )
        profile.trading_enabled = enabled
        profile.save(update_fields=("trading_enabled", "updated_at"))
        AuditEvent.objects.create(
            account=account,
            actor=user,
            event_type="trading_enabled" if enabled else "trading_disabled",
            details={"enabled": enabled},
        )
    return profile


@transaction.atomic
def set_trading_halt(user, account_id, halted, reason=""):
    account = TradingAccount.objects.select_for_update().filter(
        pk=account_id,
        user=user,
    ).first()
    if account is None:
        raise ValueError("Account not found.")

    profile, _ = RiskProfile.objects.get_or_create(account=account)
    profile.is_halted = halted
    profile.halt_reason = reason[:255] if halted else ""
    profile.halted_at = timezone.now() if halted else None
    profile.save(
        update_fields=("is_halted", "halt_reason", "halted_at", "updated_at")
    )
    AuditEvent.objects.create(
        account=account,
        actor=user,
        event_type="trading_halted" if halted else "trading_resumed",
        details={"reason": profile.halt_reason},
    )
    return profile
