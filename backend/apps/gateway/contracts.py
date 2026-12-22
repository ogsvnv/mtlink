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


@dataclass(frozen=True)
class GatewayHealth:
    available: bool
    status: str
    checked_at: datetime
    source: str
    error_code: str | None = None


@dataclass(frozen=True)
class MarketBar:
    time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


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

    def list_quotes(self, account: TradingAccount) -> list[Quote]: ...

    def list_bars(
        self,
        account: TradingAccount,
        instrument: TradingInstrument,
        timeframe: str,
        start: datetime,
        end: datetime,
        limit: int,
    ) -> list[MarketBar]: ...

    def list_positions(self, account: TradingAccount) -> list[Position]: ...

    def list_orders(self, account: TradingAccount) -> list[Order]: ...

    def list_deals(self, account: TradingAccount) -> list[Deal]: ...
