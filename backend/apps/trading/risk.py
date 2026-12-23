from dataclasses import dataclass
from datetime import timedelta, timezone as dt_timezone
from decimal import Decimal

from apps.accounts.models import TradingAccount

from django.utils import timezone

from apps.market.models import Quote
from apps.trading.models import (
    AccountRiskState,
    AuditEvent,
    Order,
    Position,
    RiskProfile,
    TradeRequest,
)


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    code: str
    message: str
    details: dict


class RiskManager:
    def evaluate(
        self,
        trade_request: TradeRequest,
        gateway,
    ) -> RiskDecision:
        account = trade_request.account
        profile = RiskProfile.objects.select_for_update().get(account=account)

        if (
            account.environment == TradingAccount.Environment.REAL
            and account.broker.adapter_key != "mt5"
        ):
            return self._reject(
                "real_account_gateway_unsupported",
                "This gateway cannot execute real-account trades.",
            )
        if not gateway.capabilities.trading:
            return self._reject(
                "trading_not_supported",
                "The configured gateway does not support trading.",
            )
        if not gateway.capabilities.quotes:
            return self._reject(
                "quotes_not_supported",
                "The configured gateway does not provide executable quotes.",
            )
        if (
            trade_request.operation in (
                TradeRequest.Operation.PLACE_PENDING_ORDER,
                TradeRequest.Operation.MODIFY_PENDING_ORDER,
                TradeRequest.Operation.CANCEL_PENDING_ORDER,
            )
            and not gateway.capabilities.orders
        ):
            return self._reject(
                "orders_not_supported",
                "The configured gateway does not support pending orders.",
            )

        if (
            trade_request.operation == TradeRequest.Operation.MODIFY_PENDING_ORDER
            and not gateway.capabilities.pending_order_modification
        ):
            return self._reject(
                "pending_order_modification_not_supported",
                "The configured gateway cannot safely modify pending orders.",
            )
        if not gateway.capabilities.positions:
            return self._reject(
                "positions_not_supported",
                "The configured gateway does not provide position data.",
            )

        if trade_request.operation == TradeRequest.Operation.CLOSE_POSITION:
            return self._evaluate_close(trade_request)
        if trade_request.operation == TradeRequest.Operation.MODIFY_POSITION_PROTECTION:
            return self._evaluate_position_protection(trade_request, profile)
        if trade_request.operation == TradeRequest.Operation.CANCEL_PENDING_ORDER:
            return self._evaluate_cancel_pending_order(trade_request)

        if not profile.trading_enabled:
            return self._reject(
                "trading_disabled",
                "Trading is disabled by the account risk profile.",
            )
        if profile.is_halted:
            return self._reject(
                "trading_halted",
                profile.halt_reason or "Trading is halted for this account.",
            )

        account_limit_decision = self._evaluate_account_limits(
            trade_request,
            profile,
        )
        if account_limit_decision is not None:
            return account_limit_decision

        if trade_request.operation in (
            TradeRequest.Operation.PLACE_PENDING_ORDER,
            TradeRequest.Operation.MODIFY_PENDING_ORDER,
        ):
            return self._evaluate_pending_order(trade_request, profile)

        instrument = trade_request.instrument
        if instrument is None or not instrument.is_active:
            return self._reject(
                "instrument_unavailable",
                "The selected instrument is not available.",
            )
        if instrument.broker_id != account.broker_id:
            return self._reject(
                "instrument_broker_mismatch",
                "The instrument does not belong to this account broker.",
            )

        if instrument.point <= 0 or instrument.contract_size <= 0:
            return self._reject(
                "invalid_instrument_specification",
                "The instrument price point and contract size must be positive.",
            )

        if (
            profile.allowed_symbols
            and instrument.symbol not in profile.allowed_symbols
        ):
            return self._reject(
                "instrument_not_allowed",
                "The instrument is not allowed by the risk profile.",
                {"symbol": instrument.symbol},
            )

        volume = trade_request.volume
        volume_error = self._validate_volume(instrument, volume)
        if volume_error:
            return volume_error

        if volume > profile.max_order_volume:
            return self._reject(
                "max_order_volume_exceeded",
                "The requested volume exceeds the account risk limit.",
                {
                    "limit": str(profile.max_order_volume),
                    "requested": str(volume),
                },
            )

        open_positions = Position.objects.filter(
            account=account,
            status=Position.Status.OPEN,
        ).count()
        if open_positions >= profile.max_open_positions:
            return self._reject(
                "max_open_positions_exceeded",
                "The maximum number of open positions has been reached.",
                {
                    "limit": profile.max_open_positions,
                    "current": open_positions,
                },
            )

        quote = Quote.objects.select_for_update().filter(
            account=account,
            instrument=instrument,
        ).first()
        if quote is None:
            return self._reject(
                "quote_unavailable",
                "No quote is available for the selected instrument.",
            )

        quote_age = timezone.now() - quote.observed_at
        if quote_age > timedelta(seconds=profile.max_quote_age_seconds):
            return self._reject(
                "quote_stale",
                "The latest quote is too old to open a position.",
                {"age_seconds": int(quote_age.total_seconds())},
            )

        if quote.bid <= 0 or quote.ask <= 0:
            return self._reject(
                "invalid_quote",
                "The current quote contains a non-positive price.",
            )

        spread_points = (quote.ask - quote.bid) / instrument.point
        if spread_points > Decimal(profile.max_spread_points):
            return self._reject(
                "max_spread_exceeded",
                "The current spread exceeds the account risk limit.",
                {
                    "limit_points": profile.max_spread_points,
                    "current_points": str(spread_points),
                },
            )

        is_buy = trade_request.operation == TradeRequest.Operation.MARKET_BUY
        if profile.require_stop_loss and trade_request.stop_loss is None:
            return self._reject(
                "stop_loss_required",
                "A Stop Loss is required by the account risk profile.",
            )
        if profile.require_take_profit and trade_request.take_profit is None:
            return self._reject(
                "take_profit_required",
                "A Take Profit is required by the account risk profile.",
            )

        if trade_request.stop_loss is not None:
            invalid_stop = (
                trade_request.stop_loss >= quote.bid
                if is_buy
                else trade_request.stop_loss <= quote.ask
            )
            if invalid_stop:
                return self._reject(
                    "invalid_stop_loss",
                    "Stop Loss must be below market for Buy and above market for Sell.",
                )
        if trade_request.take_profit is not None:
            invalid_target = (
                trade_request.take_profit <= quote.ask
                if is_buy
                else trade_request.take_profit >= quote.bid
            )
            if invalid_target:
                return self._reject(
                    "invalid_take_profit",
                    (
                        "Take Profit must be above market for Buy "
                        "and below market for Sell."
                    ),
                )

        price = quote.ask if is_buy else quote.bid
        required_margin = (
            volume * instrument.contract_size * price
            / Decimal(account.leverage or 1)
        )
        snapshot = account.snapshots.order_by("-observed_at").first()
        if (
            snapshot is None
            or snapshot.free_margin is None
            or required_margin > snapshot.free_margin
        ):
            return self._reject(
                "insufficient_free_margin",
                "There is not enough free margin for this order.",
                {
                    "required_margin": str(required_margin),
                    "free_margin": (
                        str(snapshot.free_margin)
                        if snapshot and snapshot.free_margin is not None
                        else None
                    ),
                },
            )

        return RiskDecision(
            approved=True,
            code="approved",
            message="The request passed all risk checks.",
            details={
                "symbol": instrument.symbol,
                "volume": str(volume),
                "spread_points": str(spread_points),
                "required_margin": str(required_margin),
            },
        )

    def _evaluate_cancel_pending_order(
        self,
        trade_request: TradeRequest,
    ) -> RiskDecision:
        order = trade_request.order
        if (
            order is None
            or order.account_id != trade_request.account_id
            or order.status != Order.Status.PENDING
        ):
            return self._reject(
                "order_unavailable",
                "Only an active pending order can be cancelled.",
            )
        return RiskDecision(
            approved=True,
            code="approved",
            message="The cancellation request passed validation.",
            details={
                "order_id": str(order.pk),
                "order_status": order.status,
                "trading_halt_ignored": True,
            },
        )

    def _evaluate_pending_order(
        self,
        trade_request: TradeRequest,
        profile: RiskProfile,
    ) -> RiskDecision:
        instrument = trade_request.instrument
        if instrument is None or not instrument.is_active:
            return self._reject(
                "instrument_unavailable",
                "The selected instrument is not available.",
            )
        if instrument.broker_id != trade_request.account.broker_id:
            return self._reject(
                "instrument_broker_mismatch",
                "The instrument does not belong to this account broker.",
            )
        if instrument.point <= 0 or instrument.contract_size <= 0:
            return self._reject(
                "invalid_instrument_specification",
                "The instrument price point and contract size must be positive.",
            )
        if (
            profile.allowed_symbols
            and instrument.symbol not in profile.allowed_symbols
        ):
            return self._reject(
                "instrument_not_allowed",
                "The instrument is not allowed by the risk profile.",
                {"symbol": instrument.symbol},
            )
        if trade_request.order_type not in (
            Order.OrderType.LIMIT,
            Order.OrderType.STOP,
        ):
            return self._reject(
                "unsupported_order_type",
                "Only LIMIT and STOP pending orders are supported.",
            )

        if (
            trade_request.operation == TradeRequest.Operation.MODIFY_PENDING_ORDER
            and (
                trade_request.order is None
                or trade_request.order.account_id != trade_request.account_id
                or trade_request.order.status != Order.Status.PENDING
            )
        ):
            return self._reject(
                "order_unavailable",
                "Only an active pending order can be modified.",
            )

        volume_error = self._validate_volume(instrument, trade_request.volume)
        if volume_error:
            return volume_error
        if trade_request.volume > profile.max_order_volume:
            return self._reject(
                "max_order_volume_exceeded",
                "The requested volume exceeds the account risk limit.",
                {
                    "limit": str(profile.max_order_volume),
                    "requested": str(trade_request.volume),
                },
            )
        if trade_request.price is None or trade_request.price <= 0:
            return self._reject(
                "invalid_order_price",
                "A positive pending order price is required.",
            )

        quote = Quote.objects.select_for_update().filter(
            account=trade_request.account,
            instrument=instrument,
        ).first()
        if quote is None:
            return self._reject(
                "quote_unavailable",
                "No quote is available for the selected instrument.",
            )
        quote_age = timezone.now() - quote.observed_at
        if quote_age > timedelta(seconds=profile.max_quote_age_seconds):
            return self._reject(
                "quote_stale",
                "The latest quote is too old to place or modify an order.",
                {"age_seconds": int(quote_age.total_seconds())},
            )
        if quote.bid <= 0 or quote.ask <= 0:
            return self._reject(
                "invalid_quote",
                "The current quote contains a non-positive price.",
            )

        spread_points = (quote.ask - quote.bid) / instrument.point
        if spread_points > Decimal(profile.max_spread_points):
            return self._reject(
                "max_spread_exceeded",
                "The current spread exceeds the account risk limit.",
                {
                    "limit_points": profile.max_spread_points,
                    "current_points": str(spread_points),
                },
            )

        if trade_request.side not in (Order.Side.BUY, Order.Side.SELL):
            return self._reject(
                "invalid_order_side",
                "The pending order side is invalid.",
            )
        is_buy = trade_request.side == Order.Side.BUY
        if trade_request.order_type == Order.OrderType.LIMIT:
            invalid_price = (
                trade_request.price >= quote.ask
                if is_buy
                else trade_request.price <= quote.bid
            )
            expected = "below Ask" if is_buy else "above Bid"
        else:
            invalid_price = (
                trade_request.price <= quote.ask
                if is_buy
                else trade_request.price >= quote.bid
            )
            expected = "above Ask" if is_buy else "below Bid"
        if invalid_price:
            return self._reject(
                "invalid_pending_order_price",
                f"{trade_request.side.upper()} {trade_request.order_type.upper()} price must be {expected}.",
                {
                    "price": str(trade_request.price),
                    "bid": str(quote.bid),
                    "ask": str(quote.ask),
                },
            )

        if profile.require_stop_loss and trade_request.stop_loss is None:
            return self._reject(
                "stop_loss_required",
                "A Stop Loss is required by the account risk profile.",
            )
        if profile.require_take_profit and trade_request.take_profit is None:
            return self._reject(
                "take_profit_required",
                "A Take Profit is required by the account risk profile.",
            )
        if trade_request.stop_loss is not None:
            invalid_stop = (
                trade_request.stop_loss >= trade_request.price
                if is_buy
                else trade_request.stop_loss <= trade_request.price
            )
            if invalid_stop:
                return self._reject(
                    "invalid_stop_loss",
                    "Stop Loss must be beyond the pending entry price in the loss direction.",
                )
        if trade_request.take_profit is not None:
            invalid_target = (
                trade_request.take_profit <= trade_request.price
                if is_buy
                else trade_request.take_profit >= trade_request.price
            )
            if invalid_target:
                return self._reject(
                    "invalid_take_profit",
                    "Take Profit must be beyond the pending entry price in the profit direction.",
                )

        snapshot = trade_request.account.snapshots.order_by("-observed_at").first()
        required_margin = (
            trade_request.volume
            * instrument.contract_size
            * trade_request.price
            / Decimal(trade_request.account.leverage or 1)
        )
        if snapshot is None or required_margin > snapshot.free_margin:
            return self._reject(
                "insufficient_free_margin",
                "There is not enough free margin for this pending order.",
                {
                    "required_margin": str(required_margin),
                    "free_margin": str(snapshot.free_margin) if snapshot else None,
                },
            )

        return RiskDecision(
            approved=True,
            code="approved",
            message="The pending order passed all risk checks.",
            details={
                "symbol": instrument.symbol,
                "side": trade_request.side,
                "order_type": trade_request.order_type,
                "volume": str(trade_request.volume),
                "price": str(trade_request.price),
                "spread_points": str(spread_points),
                "required_margin": str(required_margin),
            },
        )

    def _evaluate_account_limits(
        self,
        trade_request: TradeRequest,
        profile: RiskProfile,
    ) -> RiskDecision | None:
        if profile.max_daily_loss <= 0 and profile.max_drawdown_percent <= 0:
            return None

        account = trade_request.account
        snapshot = account.snapshots.order_by("-observed_at").first()
        if snapshot is None:
            return self._reject(
                "account_snapshot_unavailable",
                "Account equity is unavailable for risk checks.",
            )

        now = timezone.now()
        trading_date = now.astimezone(dt_timezone.utc).date()
        state, created = AccountRiskState.objects.select_for_update().get_or_create(
            account=account,
            defaults={
                "trading_date": trading_date,
                "day_start_equity": snapshot.equity,
                "equity_peak": snapshot.equity,
            },
        )

        if not created:
            changed_fields = []
            if state.trading_date != trading_date:
                state.trading_date = trading_date
                state.day_start_equity = snapshot.equity
                changed_fields.extend(("trading_date", "day_start_equity"))
            if snapshot.equity > state.equity_peak:
                state.equity_peak = snapshot.equity
                changed_fields.append("equity_peak")
            if changed_fields:
                state.save(update_fields=(*changed_fields, "updated_at"))

        daily_loss = max(
            state.day_start_equity - snapshot.equity,
            Decimal("0"),
        )
        if state.equity_peak > 0:
            drawdown_percent = max(
                (state.equity_peak - snapshot.equity)
                * Decimal("100")
                / state.equity_peak,
                Decimal("0"),
            )
        else:
            drawdown_percent = (
                Decimal("100")
                if snapshot.equity < state.equity_peak
                else Decimal("0")
            )

        details = {
            "equity": str(snapshot.equity),
            "trading_date": state.trading_date.isoformat(),
            "day_start_equity": str(state.day_start_equity),
            "daily_loss": str(daily_loss),
            "max_daily_loss": str(profile.max_daily_loss),
            "equity_peak": str(state.equity_peak),
            "drawdown_percent": str(drawdown_percent),
            "max_drawdown_percent": str(profile.max_drawdown_percent),
        }
        daily_limit_exceeded = (
            profile.max_daily_loss > 0
            and daily_loss >= profile.max_daily_loss
        )
        drawdown_exceeded = (
            profile.max_drawdown_percent > 0
            and drawdown_percent >= profile.max_drawdown_percent
        )
        if not daily_limit_exceeded and not drawdown_exceeded:
            return None

        breaches = []
        if daily_limit_exceeded:
            breaches.append("daily_loss")
        if drawdown_exceeded:
            breaches.append("drawdown")

        if daily_limit_exceeded and drawdown_exceeded:
            code = "account_loss_limits_exceeded"
            message = "The daily loss and drawdown limits have been exceeded."
            reason = "Daily loss and maximum drawdown limits exceeded."
        elif daily_limit_exceeded:
            code = "daily_loss_limit_exceeded"
            message = "The account daily loss limit has been reached."
            reason = "Daily loss limit exceeded."
        else:
            code = "max_drawdown_exceeded"
            message = "The account maximum drawdown limit has been reached."
            reason = "Maximum drawdown limit exceeded."

        profile.is_halted = True
        profile.halt_reason = reason
        profile.halted_at = now
        profile.save(
            update_fields=("is_halted", "halt_reason", "halted_at", "updated_at")
        )
        AuditEvent.objects.create(
            account=account,
            actor=trade_request.user,
            trade_request=trade_request,
            event_type="risk_limit_halt",
            details={**details, "breaches": breaches},
        )
        return self._reject(
            code,
            message,
            {**details, "breaches": breaches},
        )

    def _evaluate_position_protection(
        self,
        trade_request: TradeRequest,
        profile: RiskProfile,
    ) -> RiskDecision:
        position = trade_request.position
        if (
            position is None
            or position.account_id != trade_request.account_id
            or position.status != Position.Status.OPEN
        ):
            return self._reject(
                "position_unavailable",
                "Only an open position can be modified.",
            )

        instrument = position.instrument
        if instrument.broker_id != trade_request.account.broker_id:
            return self._reject(
                "instrument_broker_mismatch",
                "The position instrument does not belong to this account broker.",
            )

        quote = Quote.objects.select_for_update().filter(
            account=trade_request.account,
            instrument=instrument,
        ).first()
        if quote is None:
            return self._reject(
                "quote_unavailable",
                "No quote is available for the selected position.",
            )

        quote_age = timezone.now() - quote.observed_at
        if quote_age > timedelta(seconds=profile.max_quote_age_seconds):
            return self._reject(
                "quote_stale",
                "The latest quote is too old to modify position protection.",
                {"age_seconds": int(quote_age.total_seconds())},
            )
        if quote.bid <= 0 or quote.ask <= 0 or quote.ask < quote.bid:
            return self._reject(
                "invalid_quote",
                "The current quote is invalid.",
            )

        stop_loss = trade_request.stop_loss
        take_profit = trade_request.take_profit
        if profile.require_stop_loss and stop_loss is None:
            return self._reject(
                "stop_loss_required",
                "A Stop Loss is required by the account risk profile.",
            )
        if profile.require_take_profit and take_profit is None:
            return self._reject(
                "take_profit_required",
                "A Take Profit is required by the account risk profile.",
            )

        if position.side == Position.Side.BUY:
            invalid_stop = stop_loss is not None and stop_loss >= quote.bid
            invalid_target = take_profit is not None and take_profit <= quote.ask
        else:
            invalid_stop = stop_loss is not None and stop_loss <= quote.ask
            invalid_target = take_profit is not None and take_profit >= quote.bid

        if invalid_stop:
            return self._reject(
                "invalid_stop_loss",
                (
                    "Stop Loss must remain beyond the current market "
                    "in the loss direction."
                ),
            )
        if invalid_target:
            return self._reject(
                "invalid_take_profit",
                (
                    "Take Profit must remain beyond the current market "
                    "in the profit direction."
                ),
            )

        restricted = not profile.trading_enabled or profile.is_halted
        weakens_protection = False
        if restricted:
            old_stop = position.stop_loss
            old_target = position.take_profit
            if position.side == Position.Side.BUY:
                weakens_protection = (
                    old_stop is not None
                    and (stop_loss is None or stop_loss < old_stop)
                ) or (
                    old_target is not None
                    and (take_profit is None or take_profit > old_target)
                )
            else:
                weakens_protection = (
                    old_stop is not None
                    and (stop_loss is None or stop_loss > old_stop)
                ) or (
                    old_target is not None
                    and (take_profit is None or take_profit < old_target)
                )

        if weakens_protection:
            return self._reject(
                "protection_weakening_blocked",
                "During halt or disabled trading, protection may only be tightened or added.",
                {
                    "trading_enabled": profile.trading_enabled,
                    "is_halted": profile.is_halted,
                },
            )

        return RiskDecision(
            approved=True,
            code="approved",
            message="The position protection update passed all risk checks.",
            details={
                "position_id": str(position.pk),
                "old_stop_loss": (
                    str(position.stop_loss) if position.stop_loss is not None else None
                ),
                "new_stop_loss": str(stop_loss) if stop_loss is not None else None,
                "old_take_profit": (
                    str(position.take_profit) if position.take_profit is not None else None
                ),
                "new_take_profit": (
                    str(take_profit) if take_profit is not None else None
                ),
                "restricted_mode": restricted,
            },
        )

    def _evaluate_close(self, trade_request: TradeRequest) -> RiskDecision:
        position = trade_request.position
        if position is None or position.status != Position.Status.OPEN:
            return self._reject(
                "position_unavailable",
                "The position is not open or does not exist.",
            )
        if position.account_id != trade_request.account_id:
            return self._reject(
                "position_account_mismatch",
                "The position does not belong to this account.",
            )
        if position.instrument.broker_id != trade_request.account.broker_id:
            return self._reject(
                "instrument_broker_mismatch",
                "The position instrument does not belong to this account broker.",
            )
        if (
            position.instrument.point <= 0
            or position.instrument.contract_size <= 0
        ):
            return self._reject(
                "invalid_instrument_specification",
                "The instrument specification is invalid.",
            )
        volume = trade_request.volume
        volume_error = self._validate_volume(position.instrument, volume)
        if volume_error:
            return volume_error
        if volume > position.volume:
            return self._reject(
                "close_volume_exceeded",
                "The close volume exceeds the open position volume.",
                {
                    "open_volume": str(position.volume),
                    "requested": str(volume),
                },
            )
        return RiskDecision(
            approved=True,
            code="approved",
            message="The close request passed validation.",
            details={
                "position_id": str(position.pk),
                "volume": str(volume),
                "remaining_volume": str(position.volume - volume),
                "trading_halt_ignored": True,
            },
        )

    @staticmethod
    def _validate_volume(instrument, volume: Decimal) -> RiskDecision | None:
        if volume < instrument.min_volume or volume > instrument.max_volume:
            return RiskDecision(
                approved=False,
                code="invalid_volume",
                message="The volume is outside the instrument limits.",
                details={
                    "min_volume": str(instrument.min_volume),
                    "max_volume": str(instrument.max_volume),
                    "requested": str(volume),
                },
            )

        steps = (
            volume - instrument.min_volume
        ) / instrument.volume_step
        if steps != steps.to_integral_value():
            return RiskDecision(
                approved=False,
                code="invalid_volume_step",
                message="The volume does not match the instrument volume step.",
                details={
                    "min_volume": str(instrument.min_volume),
                    "volume_step": str(instrument.volume_step),
                    "requested": str(volume),
                },
            )
        return None

    @staticmethod
    def _reject(code: str, message: str, details: dict | None = None):
        return RiskDecision(
            approved=False,
            code=code,
            message=message,
            details=details or {},
        )
