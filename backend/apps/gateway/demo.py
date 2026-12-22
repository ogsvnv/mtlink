from django.utils import timezone

from apps.accounts.models import AccountSnapshot, TradingAccount
from apps.gateway.contracts import GatewayCapabilities, GatewayHealth
from apps.gateway.exceptions import GatewayUnavailable
from apps.market.models import Quote, TradingInstrument
from apps.trading.models import Deal, Order, Position


class DemoGateway:
    source = "demo-gateway"
    capabilities = GatewayCapabilities(
        account_info=True,
        instruments=True,
        quotes=True,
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
