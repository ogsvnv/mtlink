from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounts.models import TradingAccount
from apps.market.models import Quote
from apps.trading.models import Position, RiskProfile, TradeRequest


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

        if account.environment != TradingAccount.Environment.DEMO:
            return self._reject(
                "demo_only",
                "Trading is currently available only for Demo accounts.",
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
        if not gateway.capabilities.positions:
            return self._reject(
                "positions_not_supported",
                "The configured gateway does not provide position data.",
            )

        if trade_request.operation == TradeRequest.Operation.CLOSE_POSITION:
            return self._evaluate_close(trade_request)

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
        if snapshot is None or required_margin > snapshot.free_margin:
            return self._reject(
                "insufficient_free_margin",
                "There is not enough free margin for this order.",
                {
                    "required_margin": str(required_margin),
                    "free_margin": (
                        str(snapshot.free_margin) if snapshot else None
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
