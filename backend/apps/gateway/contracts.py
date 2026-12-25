from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from apps.accounts.models import AccountSnapshot, TradingAccount
from apps.market.models import Quote, TradingInstrument
from apps.trading.models import Deal, Order, Position


@dataclass(frozen=True)
class GatewayCapabilities:
    account_info: bool = False
    instruments: bool = False
    quotes: bool = False
    historical_data: bool = False
    synthetic_data: bool = False
    positions: bool = False
    orders: bool = False
    deal_history: bool = False
    trading: bool = False
    pending_order_modification: bool = False


@dataclass(frozen=True)
class GatewayHealth:
    available: bool
    status: str
    checked_at: datetime
    source: str
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class MarketBar:
    time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    volume_type: str = "unknown"


@dataclass(frozen=True)
class GatewayExecutionResult:
    status: str
    external_id: str
    details: dict[str, str]


class BrokerGateway(Protocol):
    source: str
    capabilities: GatewayCapabilities

    def test_connection(self, account: TradingAccount) -> GatewayHealth: ...

    def get_account_snapshot(
        self,
        account: TradingAccount,
    ) -> AccountSnapshot | None: ...

    def list_instruments(
        self,
        account: TradingAccount,
    ) -> list[TradingInstrument]: ...

    def list_quotes(
        self,
        account: TradingAccount,
        symbols: list[str] | None = None,
    ) -> list[Quote]: ...

    def list_bars(
        self,
        account: TradingAccount,
        instrument: TradingInstrument,
        timeframe: str,
        start: datetime,
        end: datetime,
        limit: int,
    ) -> list[MarketBar]: ...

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
    ) -> GatewayExecutionResult: ...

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
    ) -> GatewayExecutionResult: ...

    def modify_pending_order(
        self,
        account: TradingAccount,
        order: Order,
        volume: Decimal,
        price: Decimal,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
    ) -> GatewayExecutionResult: ...

    def cancel_pending_order(
        self,
        account: TradingAccount,
        order: Order,
    ) -> GatewayExecutionResult: ...

    def process_pending_orders(
        self,
        account: TradingAccount,
        instrument: TradingInstrument,
    ) -> int: ...

    def modify_position_protection(
        self,
        account: TradingAccount,
        position: Position,
        stop_loss: Decimal | None,
        take_profit: Decimal | None,
    ) -> GatewayExecutionResult: ...

    def close_position(
        self,
        account: TradingAccount,
        position: Position,
        volume: Decimal,
    ) -> GatewayExecutionResult: ...

    def list_positions(self, account: TradingAccount) -> list[Position]: ...

    def list_orders(self, account: TradingAccount) -> list[Order]: ...

    def list_deals(self, account: TradingAccount) -> list[Deal]: ...
