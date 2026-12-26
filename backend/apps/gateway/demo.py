import hashlib
import uuid
from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import AccountSnapshot, TradingAccount
from apps.gateway.contracts import (
    GatewayCapabilities,
    GatewayExecutionResult,
    GatewayHealth,
    MarketBar,
)
from apps.gateway.exceptions import GatewayUnavailable
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import Quote, TradingInstrument
from apps.trading.models import (
    AuditEvent,
    Deal,
    Order,
    Position,
    RiskProfile,
    TradeRequest,
)
from apps.trading.risk import RiskManager


class DemoGateway:
    source = "demo-gateway"
    capabilities = GatewayCapabilities(
        account_info=True,
        instruments=True,
        quotes=True,
        historical_data=True,
        synthetic_data=True,
        positions=True,
        orders=True,
        deal_history=True,
        trading=True,
        pending_order_modification=True,
    )

    def _validate_account(self, account):
        if (
            account.broker.adapter_key != self.source
            or account.environment != TradingAccount.Environment.DEMO
        ):
            raise GatewayUnavailable("Demo Gateway only accepts demo accounts.")

    def test_connection(self, account: TradingAccount) -> GatewayHealth:
        self._validate_account(account)
        return GatewayHealth(
            available=True,
            status="connected",
            checked_at=timezone.now(),
            source=self.source,
        )

    def get_account_snapshot(
        self,
        account: TradingAccount,
    ) -> AccountSnapshot | None:
        self._validate_account(account)
        return account.snapshots.order_by("-observed_at").first()

    def list_instruments(self, account: TradingAccount) -> list[TradingInstrument]:
        self._validate_account(account)
        return list(
            TradingInstrument.objects.filter(
                broker=account.broker,
                is_active=True,
            ).order_by("symbol")
        )

    def list_quotes(
        self,
        account: TradingAccount,
        symbols: list[str] | None = None,
    ) -> list[Quote]:
        self._validate_account(account)
        quotes = Quote.objects.filter(account=account)
        if symbols is not None:
            quotes = quotes.filter(instrument__symbol__in=symbols)
        result = list(
            quotes.select_related("instrument").order_by("instrument__symbol")
        )
        observed_at = timezone.now()
        for quote in result:
            quote.observed_at = observed_at
            quote.save(update_fields=("observed_at", "updated_at"))
        return result

    def list_bars(
        self,
        account: TradingAccount,
        instrument: TradingInstrument,
        timeframe: str,
        start: datetime,
        end: datetime,
        limit: int,
    ) -> list[MarketBar]:
        self._validate_account(account)
        interval_minutes = TIMEFRAME_MINUTES.get(timeframe)
        if interval_minutes is None:
            raise ValueError(f"Unsupported timeframe: {timeframe}")

        interval = timedelta(minutes=interval_minutes)
        interval_seconds = int(interval.total_seconds())
        start_utc = start.astimezone(datetime_timezone.utc)
        end_utc = end.astimezone(datetime_timezone.utc)
        start_timestamp = int(start_utc.timestamp())
        aligned_timestamp = start_timestamp - start_timestamp % interval_seconds
        cursor = datetime.fromtimestamp(
            aligned_timestamp,
            tz=datetime_timezone.utc,
        )

        quote = Quote.objects.filter(
            account=account,
            instrument=instrument,
        ).order_by("-observed_at").first()
        base_price = quote.bid if quote else Decimal("1")
        step = max(instrument.point * Decimal("3"), Decimal("0.00000001"))
        seed = sum(ord(character) for character in instrument.symbol) % 17 + 1
        bars = []

        while cursor < end_utc and len(bars) < limit:
            index = int(cursor.timestamp()) // interval_seconds
            open_shift = Decimal((index * 7 + seed) % 17 - 8) * step
            close_shift = Decimal((index * 13 + seed * 3) % 19 - 9) * step
            open_price = base_price + open_shift
            close_price = base_price + close_shift
            upper_wick = Decimal((index + seed) % 4 + 1) * step
            lower_wick = Decimal((index * 3 + seed) % 4 + 1) * step

            bars.append(
                MarketBar(
                    time=cursor,
                    open=open_price,
                    high=max(open_price, close_price) + upper_wick,
                    low=max(
                        min(open_price, close_price) - lower_wick,
                        Decimal("0"),
                    ),
                    close=close_price,
                    volume=Decimal(100 + (index * 11 + seed) % 900),
                    volume_type="synthetic",
                )
            )
            cursor += interval

        return bars

    @staticmethod
    def _calculate_margin(
        account: TradingAccount,
        instrument: TradingInstrument,
        price: Decimal,
        volume: Decimal,
    ) -> Decimal:
        leverage = Decimal(account.leverage or 1)
        return (
            volume * instrument.contract_size * price / leverage
        ).quantize(Decimal("0.00000001"))

    @transaction.atomic
    def execute_market_order(
        self,
        account: TradingAccount,
        instrument: TradingInstrument,
        side: str,
        volume: Decimal,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
        request_id: str,
        comment: str = "",
    ) -> GatewayExecutionResult:
        self._validate_account(account)
        if (
            instrument.broker_id != account.broker_id
            or not instrument.is_active
            or side not in (Position.Side.BUY, Position.Side.SELL)
            or volume <= 0
        ):
            raise GatewayUnavailable("The requested market order is invalid.")
        quote = Quote.objects.select_for_update().filter(
            account=account,
            instrument=instrument,
        ).first()
        if quote is None or quote.bid <= 0 or quote.ask <= 0:
            raise GatewayUnavailable("No valid quote is available for this instrument.")

        price = quote.ask if side == Position.Side.BUY else quote.bid
        position_external_id = f"DEMO-POS-{request_id[:12].upper()}"
        deal_external_id = f"DEMO-DEAL-{uuid.uuid4().hex[:12].upper()}"
        now = timezone.now()

        position = Position.objects.create(
            account=account,
            instrument=instrument,
            external_id=position_external_id,
            side=side,
            status=Position.Status.OPEN,
            volume=volume,
            open_price=price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            profit=Decimal("0"),
            swap=Decimal("0"),
            commission=Decimal("0"),
            opened_at=now,
        )
        deal = Deal.objects.create(
            account=account,
            instrument=instrument,
            external_id=deal_external_id,
            external_position_id=position_external_id,
            side=side,
            entry_type=Deal.EntryType.IN,
            volume=volume,
            price=price,
            profit=Decimal("0"),
            commission=Decimal("0"),
            swap=Decimal("0"),
            executed_at=now,
        )

        snapshot = AccountSnapshot.objects.select_for_update().filter(
            account=account
        ).order_by("-observed_at").first()
        if snapshot is None:
            raise GatewayUnavailable("Account snapshot is unavailable.")

        margin = self._calculate_margin(account, instrument, price, volume)
        snapshot.margin += margin
        snapshot.free_margin = snapshot.equity - snapshot.margin
        snapshot.observed_at = now
        snapshot.save(
            update_fields=("margin", "free_margin", "observed_at", "updated_at")
        )

        return GatewayExecutionResult(
            status="filled",
            external_id=position.external_id,
            details={
                "position_id": str(position.pk),
                "deal_id": str(deal.pk),
                "price": str(price),
                "filled_volume": str(volume),
            },
        )

    @transaction.atomic
    def place_pending_order(
        self,
        account: TradingAccount,
        instrument: TradingInstrument,
        side: str,
        order_type: str,
        volume: Decimal,
        price: Decimal,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
        request_id: str,
        comment: str = "",
    ) -> GatewayExecutionResult:
        self._validate_account(account)
        if (
            instrument.broker_id != account.broker_id
            or not instrument.is_active
            or side not in (Order.Side.BUY, Order.Side.SELL)
            or order_type not in (Order.OrderType.LIMIT, Order.OrderType.STOP)
            or volume <= 0
            or price <= 0
        ):
            raise GatewayUnavailable("The requested pending order is invalid.")

        order = Order.objects.create(
            account=account,
            instrument=instrument,
            external_id=f"DEMO-ORD-{request_id[:12].upper()}",
            side=side,
            order_type=order_type,
            status=Order.Status.PENDING,
            volume=volume,
            price=price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            created_at_broker=timezone.now(),
        )
        return GatewayExecutionResult(
            status="filled",
            external_id=order.external_id,
            details={
                "order_id": str(order.pk),
                "order_status": order.status,
                "volume": str(order.volume),
                "price": str(order.price),
            },
        )

    @transaction.atomic
    def modify_pending_order(
        self,
        account: TradingAccount,
        order: Order,
        volume: Decimal,
        price: Decimal,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
    ) -> GatewayExecutionResult:
        self._validate_account(account)
        order = Order.objects.select_for_update().filter(
            pk=order.pk,
            account=account,
        ).first()
        if order is None or order.status != Order.Status.PENDING:
            raise GatewayUnavailable("Only an active pending order can be modified.")
        if volume <= 0 or price <= 0:
            raise GatewayUnavailable("Pending order volume and price must be positive.")

        order.volume = volume
        order.price = price
        order.stop_loss = stop_loss
        order.take_profit = take_profit
        order.save(
            update_fields=(
                "volume",
                "price",
                "stop_loss",
                "take_profit",
                "updated_at",
            )
        )
        return GatewayExecutionResult(
            status="filled",
            external_id=order.external_id,
            details={
                "order_id": str(order.pk),
                "order_status": order.status,
                "volume": str(order.volume),
                "price": str(order.price),
            },
        )

    @transaction.atomic
    def cancel_pending_order(
        self,
        account: TradingAccount,
        order: Order,
    ) -> GatewayExecutionResult:
        self._validate_account(account)
        order = Order.objects.select_for_update().filter(
            pk=order.pk,
            account=account,
        ).first()
        if order is None or order.status != Order.Status.PENDING:
            raise GatewayUnavailable("Only an active pending order can be cancelled.")

        order.status = Order.Status.CANCELLED
        order.save(update_fields=("status", "updated_at"))
        return GatewayExecutionResult(
            status="filled",
            external_id=order.external_id,
            details={
                "order_id": str(order.pk),
                "order_status": order.status,
            },
        )

    @staticmethod
    def _pending_order_is_triggered(order: Order, quote: Quote) -> bool:
        is_buy = order.side == Order.Side.BUY
        if order.order_type == Order.OrderType.LIMIT:
            return quote.ask <= order.price if is_buy else quote.bid >= order.price
        if order.order_type == Order.OrderType.STOP:
            return quote.ask >= order.price if is_buy else quote.bid <= order.price
        return False

    def process_pending_orders(
        self,
        account: TradingAccount,
        instrument: TradingInstrument,
    ) -> int:
        self._validate_account(account)
        if instrument.broker_id != account.broker_id:
            return 0

        order_ids = list(
            Order.objects.filter(
                account=account,
                instrument=instrument,
                status=Order.Status.PENDING,
            )
            .order_by("created_at_broker")
            .values_list("pk", flat=True)
        )
        executed = 0
        for order_id in order_ids:
            if self._process_pending_order(account, instrument, order_id):
                executed += 1
        return executed

    @transaction.atomic
    def _process_pending_order(
        self,
        account: TradingAccount,
        instrument: TradingInstrument,
        order_id,
    ) -> bool:
        order = Order.objects.select_for_update().filter(
            pk=order_id,
            account=account,
            instrument=instrument,
            status=Order.Status.PENDING,
        ).first()
        if order is None:
            return False

        quote = Quote.objects.filter(
            account=account,
            instrument=instrument,
        ).first()
        if quote is None or not self._pending_order_is_triggered(order, quote):
            return False

        is_buy = order.side == Order.Side.BUY
        operation = (
            TradeRequest.Operation.MARKET_BUY
            if is_buy
            else TradeRequest.Operation.MARKET_SELL
        )
        user = account.user
        trigger_request = TradeRequest.objects.create(
            user=user,
            account=account,
            instrument=instrument,
            order=order,
            operation=operation,
            source=TradeRequest.Source.MANUAL,
            side=order.side,
            volume=order.volume,
            stop_loss=order.stop_loss,
            take_profit=order.take_profit,
            idempotency_key=f"demo-pending-trigger-{order.pk.hex}",
            payload_hash=hashlib.sha256(
                (
                    f"{order.pk}:{order.side}:{order.volume}:"
                    f"{quote.bid}:{quote.ask}"
                ).encode()
            ).hexdigest(),
        )

        try:
            decision = RiskManager().evaluate(trigger_request, self)
        except RiskProfile.DoesNotExist:
            decision = None

        if decision is None or not decision.approved:
            if decision and decision.code in ("trading_disabled", "trading_halted"):
                trigger_request.delete()
                return False

            now = timezone.now()
            rejection_code = (
                decision.code if decision else "risk_profile_unavailable"
            )
            rejection_message = (
                decision.message
                if decision
                else "The account risk profile is unavailable."
            )
            trigger_request.status = TradeRequest.Status.RISK_REJECTED
            trigger_request.risk_code = rejection_code
            trigger_request.risk_message = rejection_message
            trigger_request.completed_at = now
            trigger_request.save(
                update_fields=(
                    "status",
                    "risk_code",
                    "risk_message",
                    "completed_at",
                    "updated_at",
                )
            )
            order.status = Order.Status.REJECTED
            order.rejection_reason = f"{rejection_code}: {rejection_message}"[:255]
            order.save(
                update_fields=("status", "rejection_reason", "updated_at")
            )
            AuditEvent.objects.create(
                account=account,
                actor=user,
                trade_request=trigger_request,
                event_type="pending_order_rejected",
                details={
                    "order_id": str(order.pk),
                    "risk_code": rejection_code,
                    "message": rejection_message,
                },
            )
            return False

        quote = Quote.objects.get(pk=quote.pk)
        if not self._pending_order_is_triggered(order, quote):
            trigger_request.delete()
            return False

        fill_price = quote.ask if is_buy else quote.bid
        now = timezone.now()
        external_suffix = order.pk.hex[:12].upper()
        position_external_id = f"DEMO-POS-{external_suffix}"
        deal_external_id = f"DEMO-DEAL-{external_suffix}"

        position = Position.objects.create(
            account=account,
            instrument=instrument,
            external_id=position_external_id,
            side=order.side,
            status=Position.Status.OPEN,
            volume=order.volume,
            open_price=fill_price,
            stop_loss=order.stop_loss,
            take_profit=order.take_profit,
            profit=Decimal("0"),
            swap=Decimal("0"),
            commission=Decimal("0"),
            opened_at=now,
        )
        deal = Deal.objects.create(
            account=account,
            instrument=instrument,
            external_id=deal_external_id,
            external_order_id=order.external_id,
            external_position_id=position_external_id,
            side=order.side,
            entry_type=Deal.EntryType.IN,
            volume=order.volume,
            price=fill_price,
            profit=Decimal("0"),
            commission=Decimal("0"),
            swap=Decimal("0"),
            executed_at=now,
        )

        snapshot = AccountSnapshot.objects.select_for_update().filter(
            account=account
        ).order_by("-observed_at").first()
        if snapshot is None:
            raise GatewayUnavailable("Account snapshot is unavailable.")
        margin = self._calculate_margin(
            account,
            instrument,
            fill_price,
            order.volume,
        )
        snapshot.margin += margin
        snapshot.free_margin = snapshot.equity - snapshot.margin
        snapshot.observed_at = now
        snapshot.save(
            update_fields=("margin", "free_margin", "observed_at", "updated_at")
        )

        order.status = Order.Status.TRIGGERED
        order.rejection_reason = ""
        order.save(
            update_fields=("status", "rejection_reason", "updated_at")
        )

        execution_details = {
            "order_id": str(order.pk),
            "position_id": str(position.pk),
            "deal_id": str(deal.pk),
            "price": str(fill_price),
            "filled_volume": str(order.volume),
            "quote_id": str(quote.pk),
        }
        trigger_request.status = TradeRequest.Status.FILLED
        trigger_request.risk_code = decision.code
        trigger_request.risk_message = decision.message
        trigger_request.risk_details = decision.details
        trigger_request.execution_details = execution_details
        trigger_request.external_id = position.external_id
        trigger_request.completed_at = now
        trigger_request.save(
            update_fields=(
                "status",
                "risk_code",
                "risk_message",
                "risk_details",
                "execution_details",
                "external_id",
                "completed_at",
                "updated_at",
            )
        )
        AuditEvent.objects.create(
            account=account,
            actor=user,
            trade_request=trigger_request,
            event_type="pending_order_triggered",
            details=execution_details,
        )
        return True

    def process_position_protection(self, account, instrument) -> int:
        self._validate_account(account)
        if instrument.broker_id != account.broker_id:
            return 0
        ids = list(
            Position.objects.filter(
                account=account, instrument=instrument, status=Position.Status.OPEN,
            ).values_list("pk", flat=True)
        )
        return sum(self._process_position_protection(account, instrument, pk) for pk in ids)

    @transaction.atomic
    def _process_position_protection(self, account, instrument, position_id) -> bool:
        account = TradingAccount.objects.select_for_update().get(pk=account.pk)
        position = Position.objects.select_for_update().filter(
            pk=position_id, account=account, instrument=instrument,
            status=Position.Status.OPEN,
        ).first()
        if position is None:
            return False
        quote = Quote.objects.select_for_update().filter(
            account=account, instrument=instrument,
        ).first()
        if quote is None or quote.bid <= 0 or quote.ask < quote.bid:
            return False
        if position.side == Position.Side.BUY:
            stop = position.stop_loss is not None and quote.bid <= position.stop_loss
            target = position.take_profit is not None and quote.bid >= position.take_profit
        else:
            stop = position.stop_loss is not None and quote.ask >= position.stop_loss
            target = position.take_profit is not None and quote.ask <= position.take_profit
        if not stop and not target:
            return False
        result = self.close_position(account, position, position.volume)
        AuditEvent.objects.create(
            account=account, actor=account.user,
            event_type="position_protection_triggered",
            details={**result.details, "reason": "stop_loss" if stop else "take_profit",
                     "quote_id": str(quote.pk)},
        )
        return True

    @transaction.atomic
    def modify_position_protection(
        self,
        account: TradingAccount,
        position: Position,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
    ) -> GatewayExecutionResult:
        self._validate_account(account)
        position = Position.objects.select_for_update().filter(
            pk=position.pk,
            account=account,
            status=Position.Status.OPEN,
        ).first()
        if position is None:
            raise GatewayUnavailable("Only an open position can be modified.")

        position.stop_loss = stop_loss
        position.take_profit = take_profit
        position.save(
            update_fields=("stop_loss", "take_profit", "updated_at")
        )
        return GatewayExecutionResult(
            status="filled",
            external_id=position.external_id,
            details={
                "position_id": str(position.pk),
                "stop_loss": str(stop_loss) if stop_loss is not None else None,
                "take_profit": (
                    str(take_profit) if take_profit is not None else None
                ),
            },
        )

    @transaction.atomic
    def close_position(
        self,
        account: TradingAccount,
        position: Position,
        volume: Decimal,
    ) -> GatewayExecutionResult:
        self._validate_account(account)
        position = Position.objects.select_for_update().get(
            pk=position.pk,
            account=account,
        )
        if (
            position.status != Position.Status.OPEN
            or volume <= 0
            or volume > position.volume
        ):
            raise GatewayUnavailable("Position cannot be closed for this volume.")

        quote = Quote.objects.select_for_update().filter(
            account=account,
            instrument=position.instrument,
        ).first()
        if quote is None:
            raise GatewayUnavailable("No quote is available to close this position.")

        original_volume = position.volume
        is_full_close = volume == original_volume
        close_price = (
            quote.bid if position.side == Position.Side.BUY else quote.ask
        )
        direction = (
            Decimal("1")
            if position.side == Position.Side.BUY
            else Decimal("-1")
        )
        profit = (
            (close_price - position.open_price)
            * volume
            * position.instrument.contract_size
            * direction
        ).quantize(Decimal("0.00000001"))
        exit_side = (
            Deal.Side.SELL
            if position.side == Position.Side.BUY
            else Deal.Side.BUY
        )
        released_position_profit = (
            position.profit * volume / original_volume
        ).quantize(Decimal("0.00000001"))
        released_swap = (
            position.swap * volume / original_volume
        ).quantize(Decimal("0.00000001"))
        released_commission = (
            position.commission * volume / original_volume
        ).quantize(Decimal("0.00000001"))
        released_unrealized_net = (
            released_position_profit + released_swap + released_commission
        )
        balance_change = profit + released_swap + released_commission

        deal = Deal.objects.create(
            account=account,
            instrument=position.instrument,
            external_id=f"DEMO-DEAL-{uuid.uuid4().hex[:12].upper()}",
            external_position_id=position.external_id,
            side=exit_side,
            entry_type=Deal.EntryType.OUT,
            volume=volume,
            price=close_price,
            profit=profit,
            commission=released_commission,
            swap=released_swap,
            executed_at=timezone.now(),
        )

        snapshot = AccountSnapshot.objects.select_for_update().filter(
            account=account
        ).order_by("-observed_at").first()
        if snapshot is None:
            raise GatewayUnavailable("Account snapshot is unavailable.")

        released_margin_basis = self._calculate_margin(
            account,
            position.instrument,
            position.open_price,
            volume,
        )
        if is_full_close:
            position.status = Position.Status.CLOSED
        else:
            position.volume -= volume
            position.profit -= released_position_profit
            position.swap -= released_swap
            position.commission -= released_commission
        position.save(
            update_fields=(
                "status",
                "volume",
                "profit",
                "swap",
                "commission",
                "updated_at",
            )
        )

        remaining_positions = Position.objects.filter(
            account=account,
            status=Position.Status.OPEN,
        ).select_related("instrument")
        remaining_margin_basis = sum(
            (
                self._calculate_margin(
                    account,
                    item.instrument,
                    item.open_price,
                    item.volume,
                )
                for item in remaining_positions
            ),
            Decimal("0"),
        )
        total_margin_basis = remaining_margin_basis + released_margin_basis
        released_margin = (
            snapshot.margin * released_margin_basis / total_margin_basis
            if total_margin_basis
            else snapshot.margin
        ).quantize(Decimal("0.00000001"))
        snapshot.balance += balance_change
        snapshot.equity += balance_change - released_unrealized_net
        snapshot.margin = max(
            snapshot.margin - released_margin,
            Decimal("0"),
        )
        snapshot.free_margin = snapshot.equity - snapshot.margin
        snapshot.observed_at = timezone.now()
        snapshot.save(
            update_fields=(
                "balance",
                "equity",
                "margin",
                "free_margin",
                "observed_at",
                "updated_at",
            )
        )

        return GatewayExecutionResult(
            status="filled" if is_full_close else "partially_filled",
            external_id=deal.external_id,
            details={
                "position_id": str(position.pk),
                "deal_id": str(deal.pk),
                "price": str(close_price),
                "filled_volume": str(volume),
                "profit": str(profit),
                "commission": str(released_commission),
                "swap": str(released_swap),
                "balance_change": str(balance_change),
                "released_unrealized_net": str(released_unrealized_net),
                "remaining_volume": (
                    "0" if is_full_close else str(position.volume)
                ),
            },
        )

    def list_positions(self, account: TradingAccount) -> list[Position]:
        self._validate_account(account)
        return list(
            Position.objects.filter(
                account=account,
                status=Position.Status.OPEN,
            )
            .select_related("instrument")
            .order_by("-opened_at")
        )

    def list_orders(self, account: TradingAccount) -> list[Order]:
        self._validate_account(account)
        return list(
            Order.objects.filter(account=account)
            .select_related("instrument")
            .order_by("-created_at_broker")
        )

    def list_deals(self, account: TradingAccount) -> list[Deal]:
        self._validate_account(account)
        return list(
            Deal.objects.filter(account=account)
            .select_related("instrument")
            .order_by("-executed_at")
        )
