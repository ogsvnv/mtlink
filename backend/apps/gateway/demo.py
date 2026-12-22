from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal

from django.utils import timezone

from apps.accounts.models import AccountSnapshot, TradingAccount
from apps.gateway.contracts import (
    GatewayCapabilities,
    GatewayHealth,
    MarketBar,
)
from apps.gateway.exceptions import GatewayUnavailable
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import Quote, TradingInstrument
from apps.trading.models import Deal, Order, Position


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
        trading=False,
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

    def list_quotes(self, account: TradingAccount) -> list[Quote]:
        self._validate_account(account)
        return list(
            Quote.objects.filter(account=account)
            .select_related("instrument")
            .order_by("instrument__symbol")
        )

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
                )
            )
            cursor += interval

        return bars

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
            Order.objects.filter(
                account=account,
                status=Order.Status.PENDING,
            )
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
