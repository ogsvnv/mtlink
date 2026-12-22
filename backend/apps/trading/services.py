import hashlib
import json
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import TradingAccount
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.registry import get_gateway
from apps.market.models import TradingInstrument
from apps.trading.models import (
    AuditEvent,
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
        "volume": _canonical_decimal(payload.get("volume")),
        "stop_loss": _canonical_decimal(payload.get("stop_loss")),
        "take_profit": _canonical_decimal(payload.get("take_profit")),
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
    volume = payload.get("volume")

    if payload["operation"] == TradeRequest.Operation.CLOSE_POSITION:
        position = Position.objects.select_for_update().filter(
            pk=payload["position_id"],
            account=account,
        ).first()
        if position is None:
            raise ValueError("Position not found for this account.")
        volume = volume or position.volume
        instrument = position.instrument
    else:
        instrument = TradingInstrument.objects.filter(
            broker=account.broker,
            symbol=payload["symbol"],
            is_active=True,
        ).first()
        if instrument is None:
            raise ValueError("Instrument not found for this account broker.")

    request = TradeRequest(
        user=user,
        account=account,
        instrument=instrument,
        position=position,
        operation=payload["operation"],
        source=TradeRequest.Source.MANUAL,
        volume=volume,
        stop_loss=payload.get("stop_loss"),
        take_profit=payload.get("take_profit"),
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
def submit_trade_request(user, account_id, payload, idempotency_key):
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
            if trade_request.operation == TradeRequest.Operation.CLOSE_POSITION:
                result = gateway.close_position(
                    account=account,
                    position=trade_request.position,
                    volume=trade_request.volume,
                )
            else:
                side = (
                    Position.Side.BUY
                    if trade_request.operation == TradeRequest.Operation.MARKET_BUY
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
                )
            if result.status not in ("filled", "partially_filled"):
                raise GatewayUnavailable(
                    "Gateway returned an unsupported execution status."
                )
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

    trade_request.status = (
        TradeRequest.Status.FILLED
        if result.status == "filled"
        else TradeRequest.Status.PARTIALLY_FILLED
    )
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
